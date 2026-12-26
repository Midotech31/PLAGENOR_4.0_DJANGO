import logging
from functools import wraps

from botocore.exceptions import BotoCoreError, ClientError
from django.contrib import messages
from django.core.exceptions import ValidationError
from core.media_paths import canonical_media_path, validate_storage_path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from core.report_integrity import verified_report_bytes
from django.db import transaction
from django.db.models import F, Q
from django.http import (
    FileResponse, Http404, HttpResponse, HttpResponseForbidden, JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone, translation
from django.utils.cache import add_never_cache_headers
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.exceptions import PlagenorError
from core.models import Request
from core.ratelimit import rate_limit
from dashboard.utils import redirect_to_detail, safe_int

logger = logging.getLogger('plagenor.reports')


_SENT = {'IBTIKAR': 'SENT_TO_REQUESTER', 'GENOCLAB': 'SENT_TO_CLIENT'}
_ARCHIVE = {'COMPLETED', 'CLOSED', 'ARCHIVED'}
_MANAGERS = {'SUPER_ADMIN', 'PLATFORM_ADMIN', 'FINANCE'}


def _staff_preview(user, req):
    if not getattr(user, 'is_authenticated', False) or not user.is_active:
        return False
    if user.role in _MANAGERS:
        return True
    return user.role == 'MEMBER' and (
        (req.assigned_to_id and req.assigned_to.user_id == user.pk)
        or req.informed_members.filter(user_id=user.pk).exists()
    )


def _released(req):
    """A QR/token can predate upload. Never infer release from a filename or archive.

    Check the latest review and dispatch, ignoring annotation-only and closure
    events. An old dispatch cannot authorise a later upload or a forced jump.
    """
    sent = _SENT.get(req.channel)
    if not sent or not req.report_file or (req.status != sent and req.status not in _ARCHIVE):
        return False
    events = req.history.exclude(from_status=F('to_status')).exclude(
        to_status__in=_ARCHIVE,
    ).order_by('-created_at', '-pk').values_list('from_status', 'to_status', 'forced')[:2]
    return list(events) == [
        ('REPORT_VALIDATED', sent, False),
        ('REPORT_UPLOADED', 'REPORT_VALIDATED', False),
    ]


def _recipient(user, req):
    # The private link remains a guest capability. A signed-in third party
    # cannot act on the recipient's behalf, even when authorised to review.
    return (not user.is_authenticated or
            (user.is_active and user.role in ('CLIENT', 'REQUESTER') and req.requester_id == user.pk))


def _private(response):
    add_never_cache_headers(response)
    response['Referrer-Policy'] = 'no-referrer'
    return response


def _handle_storage_errors(view):
    """Handle remote failures outside the transaction, without exposing storage details."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except (ClientError, BotoCoreError) as exc:
            if isinstance(exc, ClientError):
                status = exc.response.get('ResponseMetadata', {}).get('HTTPStatusCode')
                code = exc.response.get('Error', {}).get('Code')
                if status == 404 or code in ('404', 'NoSuchKey', 'NotFound'):
                    raise Http404 from None
            logger.warning('Media storage unavailable: %s', type(exc).__name__)
            response = HttpResponse(_('Erreur réseau, veuillez réessayer.'), status=503,
                                    content_type='text/plain; charset=utf-8')
            response['Retry-After'] = '60'
            return _private(response)
    return wrapped


def _available(req):
    try:
        key = validate_storage_path(default_storage, req.report_file.name)
        if not key.startswith('reports/') or not default_storage.exists(key):
            return False
        req._checked_report = verified_report_bytes(req)
        return True
    except BotoCoreError:
        # Some SDK timeouts are also OSError: they are not missing objects.
        raise
    except (ValidationError, OSError):
        return False


def _report_for_read(user, req):
    reviewer = _staff_preview(user, req)
    if not reviewer and not (_recipient(user, req) and _released(req)):
        raise Http404
    return reviewer


@_handle_storage_errors
def report_viewer(request, token):
    """Read-only viewer. The consultation beacon is not receipt confirmation."""
    req = get_object_or_404(Request, report_token=token)
    reviewer = _report_for_read(request.user, req)
    if not _available(req):
        raise Http404
    return _private(render(request, 'dashboard/report_viewer.html', {
        'req': req,
        'is_staff_viewer': reviewer,
    }))


@require_POST
@rate_limit('report_delivery', limit=30, window=3600)
@_handle_storage_errors
def mark_report_delivered(request, token):
    """POST beacon fired by the report viewer page on first display.

    Idempotent: the row is locked, the boolean is flipped only when it
    was False, and only the two delivery fields are written. Admin edits
    to price/status that landed between page render and beacon fire are
    therefore never clobbered.
    """
    with transaction.atomic():
        req = (
            Request.objects.select_for_update()
            .filter(report_token=token)
            .first()
        )
        if not req or not _recipient(request.user, req) or not _released(req) or not _available(req):
            return HttpResponse(status=404)
        if not req.report_delivered:
            req.report_delivered = True
            req.report_delivered_at = timezone.now()
            req.save(update_fields=['report_delivered', 'report_delivered_at'])
            _notify_report_consulted(req)
    return HttpResponse(status=204)


def _notify_report_consulted(req):
    """Notify admins + assigned analyst that the report was opened."""
    try:
        from notifications.models import Notification
        from accounts.models import User
        msg = f"Rapport {req.display_id} consulté"
        admins = User.objects.filter(role__in=['SUPER_ADMIN', 'PLATFORM_ADMIN'])
        for admin in admins:
            Notification.objects.create(
                user=admin, message=msg, request=req,
                notification_type='REPORT',
            )
        if req.assigned_to and req.assigned_to.user_id:
            Notification.objects.create(
                user=req.assigned_to.user, message=msg, request=req,
                notification_type='REPORT',
            )
    except Exception:
        logger.exception(
            "Failed to create report-consulted notifications for %s",
            req.display_id,
        )


@rate_limit('report_rating', limit=10, window=3600)
@_handle_storage_errors
def rate_report(request, token):
    """Handle star rating submission from the public report viewer."""
    if request.method != 'POST':
        return redirect('report_view', token=token)
    rating = safe_int(request.POST.get('rating'))
    if not (1 <= rating <= 5):
        return redirect('report_view', token=token)
    comment = (request.POST.get('comment', '') or '').strip()[:2000]
    with transaction.atomic():
        req = (
            Request.objects.select_for_update()
            .filter(report_token=token)
            .first()
        )
        if not req or not _recipient(request.user, req) or not _released(req) or not _available(req):
            raise Http404
        req.service_rating = rating
        req.rating_comment = comment
        req.rated_at = timezone.now()
        req.save(update_fields=['service_rating', 'rating_comment', 'rated_at'])
    return redirect('report_view', token=token)


@require_POST
@rate_limit('report_citation', limit=20, window=3600)
@_handle_storage_errors
def acknowledge_citation(request, token):
    """Mark citation as acknowledged for this report (called via AJAX)."""
    with transaction.atomic():
        req = Request.objects.select_for_update().filter(report_token=token).first()
        if not req or not _recipient(request.user, req) or not _released(req) or req.channel != 'IBTIKAR' or not _available(req):
            return JsonResponse({'ok': False}, status=404)
        if not req.citation_acknowledged:
            req.citation_acknowledged = True
            req.save(update_fields=['citation_acknowledged'])
        return JsonResponse({'ok': True})


@_handle_storage_errors
def download_report(request, token):
    """Opening a stream does not establish delivery or confirm receipt."""
    req = get_object_or_404(Request, report_token=token)
    reviewer = _report_for_read(request.user, req)
    if not _available(req):
        raise Http404
    if not reviewer and req.channel == 'IBTIKAR' and not req.citation_acknowledged:
        return _private(redirect('report_view', token=token))
    from pathlib import PurePosixPath
    extension = PurePosixPath(req.report_file.name).suffix.lower() or '.pdf'
    return _private(_stream(req.report_file.name, snapshot=req._checked_report, as_attachment=True,
                            filename=f"{req.display_id}_rapport{extension}"))


def _stream(key, *, snapshot=None, **kwargs):
    try:
        handle = ContentFile(snapshot, name=key) if snapshot is not None else default_storage.open(key, 'rb')
        try:
            return FileResponse(handle, **kwargs)
        except Exception:
            # A remote file may be fetched lazily as FileResponse sets its headers.
            handle.close()
            raise
    except BotoCoreError:
        raise
    except OSError:
        # Local removal or object-store disappearance between check and open.
        raise Http404 from None


@_handle_storage_errors
def confirm_report_receipt(request, pk, channel):
    """One explicit owner action, with atomic completion, debit and notifications."""
    from accounts.models import User
    from core.workflow import transition
    from notifications.models import Notification

    if request.method != 'POST':
        return HttpResponseForbidden()
    try:
        with transaction.atomic():
            req = get_object_or_404(Request.objects.select_for_update(), pk=pk,
                                    requester=request.user, channel=channel)
            if req.receipt_confirmed and req.status in _ARCHIVE:
                return redirect_to_detail(request, req)
            if req.status != _SENT[channel] or not _released(req) or not _available(req):
                messages.error(request, _('Le rapport n’est pas disponible pour confirmation.'))
                return redirect_to_detail(request, req)
            req.receipt_confirmed = True
            req.receipt_confirmed_at = timezone.now()
            req.save(update_fields=['receipt_confirmed', 'receipt_confirmed_at'])
            transition(req, 'COMPLETED', request.user, notes='Réception confirmée par le destinataire')
            recipients = Q(role__in=['SUPER_ADMIN', 'PLATFORM_ADMIN'])
            if req.assigned_to_id:
                recipients |= Q(pk=req.assigned_to.user_id)
            for user in User.objects.filter(recipients, is_active=True):
                with translation.override(user.preferred_language or 'fr'):
                    Notification.objects.create(
                        user=user, request=req, notification_type='WORKFLOW',
                        message=_('Réception confirmée pour %(ref)s.') % {'ref': req.display_id},
                    )
    except BotoCoreError:
        # Endpoint configuration errors may also inherit ValueError.
        raise
    except (PlagenorError, ValidationError, ValueError):
        messages.error(request, _('La réception n’a pas été confirmée. Vérifiez le dossier avant de réessayer.'))
    else:
        messages.success(request, _('Réception confirmée pour %(ref)s.') % {'ref': req.display_id})
    return redirect_to_detail(request, req)


@_handle_storage_errors
def protected_report_media(request, path):
    """Gate direct ``/media/reports/<file>`` access behind the citation clause.

    Report files live under ``MEDIA_ROOT/reports/`` and would otherwise be
    served raw by the static media handler. Raw filenames are not access
    tokens: only internal staff or the authenticated request owner may use
    this route. External/guest delivery uses the unguessable report token.
    """
    try:
        rel = canonical_media_path(f"reports/{path}")
    except ValidationError:
        raise Http404("Fichier introuvable")
    req = Request.objects.filter(report_file=rel).first()
    # Raw storage names are not authorization capabilities.  Anonymous users
    # must use the unguessable report-token route; otherwise a predictable
    # GENOCLAB filename could expose a confidential commercial report.
    if req is None:
        raise Http404("Fichier introuvable")
    if not request.user.is_authenticated:
        raise Http404
    reviewer = _report_for_read(request.user, req)
    if not _available(req):
        raise Http404
    if not reviewer and req.channel == 'IBTIKAR' and not req.citation_acknowledged:
        if req.report_token:
            return _private(redirect('report_view', token=req.report_token))
        return HttpResponseForbidden(
            "Veuillez accepter la clause d'auteur et de citation avant de "
            "télécharger le rapport."
        )
    return _private(_stream(rel, snapshot=req._checked_report))


# Prefixes anyone may fetch: shown on public pages (login avatars, service
# cards). Everything else carries business data and is authorised below.
_PUBLIC_MEDIA_PREFIXES = ('avatars/', 'service_images/')
# Purchase orders / payment receipts: confidential commercial documents.
_OWNER_MEDIA_PREFIXES = ('orders/', 'payments/')


def _may_access_media(user, path) -> bool:
    """Fail closed for member files with no matching current responsibility."""
    try:
        path = canonical_media_path(path)
    except ValidationError:
        return False
    if path.startswith(_PUBLIC_MEDIA_PREFIXES):
        return True
    if not getattr(user, 'is_authenticated', False) or not user.is_active:
        return False
    if user.role in _MANAGERS:
        return True
    if path.startswith(_OWNER_MEDIA_PREFIXES):
        scope = Q(assigned_to__user=user) if user.role == 'MEMBER' else Q(requester=user)
        return Request.objects.filter(Q(order_file=path) | Q(payment_receipt_file=path), scope).exists()
    if user.role == 'MEMBER' and path.startswith('gifts/'):
        from accounts.models import MemberProfile
        return MemberProfile.objects.filter(user=user, gift_image=path).exists()
    return False


@_handle_storage_errors
def serve_media(request, path):
    """Stream ordinary uploaded media through the configured storage backend.

    Report PDFs are NOT served here — they have their own gated route
    (``protected_report_media``), declared before this catch-all so it wins.
    The ``reports/`` guard below is defensive in case routing order ever
    changes. This view exists because media lives on Supabase Storage (or the
    local disk in dev) and must be streamed by Django: ``MEDIA_ROOT`` is not
    web-served in production, and the bucket is private.

    Access control lives in ``_may_access_media``; denials answer 404 (not
    403) so unauthorized probing cannot confirm that a file exists.
    """
    try:
        path = canonical_media_path(path)
    except ValidationError:
        raise Http404("Fichier introuvable")
    if path.startswith(('reports/', 'ibtikar_attachments/', 'database_backups/')):
        raise Http404("Fichier introuvable")
    if not _may_access_media(request.user, path):
        raise Http404("Fichier introuvable")
    try:
        validate_storage_path(default_storage, path)
    except (ValidationError, OSError):
        raise Http404("Fichier introuvable")
    if not default_storage.exists(path):
        raise Http404("Fichier introuvable")
    response = _stream(path)
    return response if path.startswith(_PUBLIC_MEDIA_PREFIXES) else _private(response)
