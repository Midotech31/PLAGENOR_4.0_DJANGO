"""Private, declared references for one report revision. Never a scientific sign-off."""
import re
from django.utils.translation import gettext as _


FIELDS = ('run', 'raw_ref', 'raw_sha256', 'interpretation_ref', 'interpretation_sha256',
          'method', 'signature', 'reason')


def trace_annex(req, post):
    """Called with the request locked, before saving any file.

    An unprovided annex is distinct from a malformed one. A reference can point
    to a versioned bundle manifest where multiple source files are involved.
    """
    fields = {}
    for field in FIELDS:
        values = post.getlist('trace_' + field)
        if len(values) > 1:
            raise ValueError(_('Référence en double.'))
        fields[field] = values[0] if values else ''
    if not any(fields.values()):
        # A correction cannot silently sever a previous provenance chain.
        from core.report_integrity import current_report_trace
        if req.report_file and current_report_trace(req):
            raise ValueError(_('Complétez les références de traçabilité sans espaces en début ou fin.'))
        return {}
    for key, value in fields.items():
        if (not value and key not in ('signature', 'reason')) or (
                len(value) > 160 or value.strip() != value or (value and not value.isprintable())):
            raise ValueError(_('Complétez les références de traçabilité sans espaces en début ou fin.'))
        if key.endswith('_sha256') and not re.fullmatch('[0-9a-fA-F]{64}', value):
            raise ValueError(_('Chaque empreinte SHA-256 doit comporter 64 caractères hexadécimaux.'))
    run = req.erp_runs.select_for_update().filter(
        code=fields['run'], active=True, status='COMPLETED', profile__service_id=req.service_id,
    ).first()
    if not run:
        raise ValueError(_('Série introuvable, annulée ou non terminée pour cette demande.'))
    if req.history.filter(to_status='REPORT_UPLOADED').exists() and not fields['reason']:
        raise ValueError(_('Précisez le motif de la nouvelle version.'))
    return {
        **fields, 'run_id': str(run.pk),
        'input_ids': [str(pk) for pk in run.inputs.order_by('pk').values_list('pk', flat=True)],
        'consumption_ids': [str(pk) for pk in run.consumptions.order_by('pk').values_list('pk', flat=True)],
    }
