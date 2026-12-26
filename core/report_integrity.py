"""Private, transaction-bound evidence for the actual report bytes.

These records attest to file identity, not a signature or scientific approval.
Legacy events are not backfilled. New uploads use reserved v2- keys so that
a missing evidence row can never downgrade a new file to a historical one.
"""
from hashlib import sha256
import json

from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db.models import F
from django.utils.translation import gettext as _

from core.exceptions import InvalidTransitionError
from core.media_paths import validate_storage_path
from core.models import IssuedDocument


REPORT_EVENTS = ('REPORT_UPLOADED', 'REPORT_VALIDATED', 'SENT_TO_CLIENT', 'SENT_TO_REQUESTER')
_KIND = 'report-proof'


def _check(condition):
    if not condition:
        raise ValidationError(_('Intégrité du rapport non vérifiée.'))


def _snapshot(req):
    key = validate_storage_path(default_storage, req.report_file.name)
    _check(key.startswith('reports/'))
    limit = getattr(settings, 'UPLOAD_MAX_BYTES', 10 * 1024 * 1024)
    with default_storage.open(key, 'rb') as source:
        if source.seekable():
            source.seek(0)
        data = source.read(limit + 1)
    _check(0 < len(data) <= limit)
    return data


def _proof(req, before=None):
    # One indexed lookup for a bounded history window, one for the evidence.
    # A new upload begins a distinct version, even after a return for revision.
    events = []
    history = req.history.filter(to_status__in=REPORT_EVENTS).exclude(from_status=F('to_status'))
    if before:
        history = history.exclude(pk=before.pk)
    for event in history.order_by('-created_at', '-pk')[:3]:
        events.append(event)
        if event.to_status == 'REPORT_UPLOADED':
            break
    rows = {row.number: row for row in IssuedDocument.objects.filter(
        kind=_KIND, number__in=[str(e.pk) for e in events])}
    previous = None
    proof = None
    if before and before.from_status == 'REPORT_VALIDATED':
        # The delivery guard also requires this exact unforced review. Check it
        # before sending an email, including for legacy files without evidence.
        review = req.history.exclude(pk=before.pk).exclude(from_status=F('to_status')).order_by(
            '-created_at', '-pk').first()
        _check(review and not review.forced and review.from_status == 'REPORT_UPLOADED'
               and review.to_status == 'REPORT_VALIDATED')
    strict = bool(req.report_file) and req.report_file.name.startswith('reports/v2-')
    if strict:
        _check(events and events[-1].to_status == 'REPORT_UPLOADED')
    for event in reversed(events):
        row = rows.get(str(event.pk))
        if row is None:
            _check(not strict and proof is None)
            continue
        data = bytes(row.content)
        _check(sha256(data).hexdigest() == row.sha256)
        try:
            record = json.loads(data)
        except ValueError as exc:
            raise ValidationError(_('Intégrité du rapport non vérifiée.')) from exc
        _check(isinstance(record, dict) and isinstance(record.get('trace'), dict)
               and {'request', 'channel', 'key', 'event', 'actor', 'owner', 'service',
                    'previous', 'status', 'sha256'} <= record.keys())
        _check(not event.forced and record['event'] == event.pk
               and record['request'] == str(req.pk) and record['channel'] == req.channel
               and record['owner'] == req.requester_id and record['service'] == str(req.service_id)
               # RequestHistory.actor is SET_NULL on account deletion. Keep
               # the recorded ID in the proof; never allow a different actor.
               and (event.actor_id is None or record['actor'] == event.actor_id)
               and record['status'] == event.to_status and record['previous'] == previous
               and record['key'] == req.report_file.name
               and (proof is None or record['sha256'] == proof['sha256']))
        previous = row.sha256
        proof = record
    return proof, previous


def current_report_trace(req):
    """Return only the analyst's annex for an authorised review screen."""
    try:
        proof, _digest = _proof(req)
    except ValidationError:
        return {}
    return proof['trace'] if proof else {}


def verified_report_bytes(req):
    """Serve exactly the verified snapshot. Never reopen a checked object."""
    proof, _digest = _proof(req)
    if proof is None:
        return None  # Existing release: keep its former history and access checks.
    data = _snapshot(req)
    _check(sha256(data).hexdigest() == proof['sha256'])
    return data


def record_report_evidence(req, event, trace, upload_sha=None):
    """Called only inside the transition transaction, under the request lock."""
    try:
        data = _snapshot(req)
        digest = sha256(data).hexdigest()
        _check(upload_sha is None or digest == upload_sha)
        previous = None
        if event.to_status != 'REPORT_UPLOADED':
            prior, previous = _proof(req, before=event)
            if prior:
                _check(prior['status'] == event.from_status and prior['sha256'] == digest)
                trace = prior['trace']
    except (OSError, ClientError, BotoCoreError, ValidationError) as exc:
        raise InvalidTransitionError(_(
            'Rapport indisponible ou modifié. Vérifiez la version avant de poursuivre.'
        )) from exc
    payload = json.dumps({
        'request': str(req.pk), 'channel': req.channel, 'key': req.report_file.name,
        'sha256': digest, 'event': event.pk, 'actor': event.actor_id,
        'owner': req.requester_id, 'service': str(req.service_id),
        'status': event.to_status, 'trace': trace or {}, 'previous': previous,
    }, sort_keys=True, separators=(',', ':')).encode()
    IssuedDocument.objects.create(kind=_KIND, number=str(event.pk),
                                  content=payload, sha256=sha256(payload).hexdigest())
