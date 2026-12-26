from django.utils.translation import gettext as _
# core/workflow.py — PLAGENOR 4.0 Workflow Engine (Django)
# Integrates state_machine.py transitions with role-based permission checks.

import logging

from django.db import transaction

from core.models import Request, RequestHistory

logger = logging.getLogger('plagenor.workflow')
from core.state_machine import (
    IBTIKAR_TRANSITIONS,
    GENOCLAB_TRANSITIONS,
    get_allowed_next_states,
    validate_transition,
    is_terminal,
)
from core.exceptions import InvalidTransitionError, AuthorizationError
from core.audit import log_workflow_transition
from core.report_integrity import REPORT_EVENTS, record_report_evidence

# Role-based permissions: which roles can trigger which transitions.
# Format: {(from_status, to_status): [allowed_roles]}
#
# This map MUST cover every edge declared in core/state_machine.py — any edge
# missing here is denied by default (see check_role_permission). SUPER_ADMIN
# always bypasses this map, and forced transitions skip it entirely.
_ADMINS = ['SUPER_ADMIN', 'PLATFORM_ADMIN']

ROLE_PERMISSIONS = {
    # ── IBTIKAR ──────────────────────────────────────────────────────────
    ('DRAFT', 'SUBMITTED'): _ADMINS + ['REQUESTER'],
    ('SUBMITTED', 'VALIDATION_PEDAGOGIQUE'): _ADMINS,
    ('SUBMITTED', 'REJECTED'): _ADMINS,
    ('VALIDATION_PEDAGOGIQUE', 'VALIDATION_FINANCE'): _ADMINS,
    ('VALIDATION_PEDAGOGIQUE', 'REJECTED'): _ADMINS,
    ('VALIDATION_FINANCE', 'PLATFORM_NOTE_GENERATED'): _ADMINS + ['FINANCE'],
    ('VALIDATION_FINANCE', 'REJECTED'): _ADMINS + ['FINANCE'],
    ('PLATFORM_NOTE_GENERATED', 'IBTIKAR_SUBMISSION_PENDING'): _ADMINS,
    ('IBTIKAR_SUBMISSION_PENDING', 'IBTIKAR_CODE_SUBMITTED'): _ADMINS + ['REQUESTER'],
    ('IBTIKAR_CODE_SUBMITTED', 'ASSIGNED'): _ADMINS,
    ('ANALYSIS_FINISHED', 'REPORT_UPLOADED'): _ADMINS + ['MEMBER'],
    ('REPORT_VALIDATED', 'SENT_TO_REQUESTER'): _ADMINS,
    ('SENT_TO_REQUESTER', 'COMPLETED'): _ADMINS + ['REQUESTER'],
    ('COMPLETED', 'CLOSED'): _ADMINS,
    # ── Shared analyst workflow (both channels) ──────────────────────────
    ('ASSIGNED', 'APPOINTMENT_PROPOSED'): _ADMINS + ['MEMBER'],
    ('APPOINTMENT_PROPOSED', 'APPOINTMENT_CONFIRMED'): _ADMINS + ['MEMBER', 'REQUESTER', 'CLIENT'],
    ('APPOINTMENT_CONFIRMED', 'SAMPLE_RECEIVED'): _ADMINS + ['MEMBER'],
    ('SAMPLE_RECEIVED', 'ANALYSIS_STARTED'): _ADMINS + ['MEMBER'],
    ('ANALYSIS_STARTED', 'ANALYSIS_FINISHED'): _ADMINS + ['MEMBER'],
    ('REPORT_UPLOADED', 'REPORT_VALIDATED'): _ADMINS,
    ('REPORT_UPLOADED', 'ANALYSIS_STARTED'): _ADMINS,  # revision loop
    # ── GENOCLAB ─────────────────────────────────────────────────────────
    ('REQUEST_CREATED', 'QUOTE_DRAFT'): _ADMINS,
    ('REQUEST_CREATED', 'REJECTED'): _ADMINS,
    ('QUOTE_DRAFT', 'QUOTE_SENT'): _ADMINS,
    ('QUOTE_DRAFT', 'REJECTED'): _ADMINS,
    ('QUOTE_SENT', 'QUOTE_VALIDATED_BY_CLIENT'): _ADMINS + ['CLIENT'],
    ('QUOTE_SENT', 'QUOTE_REJECTED_BY_CLIENT'): _ADMINS + ['CLIENT'],
    ('QUOTE_REJECTED_BY_CLIENT', 'QUOTE_DRAFT'): _ADMINS,  # admin renegotiates after rejection
    ('QUOTE_VALIDATED_BY_CLIENT', 'ORDER_UPLOADED'): _ADMINS + ['CLIENT'],
    ('ORDER_UPLOADED', 'INVOICE_GENERATED'): _ADMINS + ['FINANCE'],
    ('INVOICE_GENERATED', 'ASSIGNED'): _ADMINS,
    ('ANALYSIS_FINISHED', 'PAYMENT_PENDING'): _ADMINS + ['MEMBER'],
    ('PAYMENT_PENDING', 'PAYMENT_PROOF_UPLOADED'): _ADMINS + ['CLIENT'],
    ('PAYMENT_PROOF_UPLOADED', 'PAYMENT_CONFIRMED'): _ADMINS + ['FINANCE'],
    ('PAYMENT_PROOF_UPLOADED', 'PAYMENT_PENDING'): _ADMINS + ['FINANCE'],
    ('PAYMENT_CONFIRMED', 'REPORT_UPLOADED'): _ADMINS + ['MEMBER'],
    ('REPORT_VALIDATED', 'SENT_TO_CLIENT'): _ADMINS,
    ('SENT_TO_CLIENT', 'COMPLETED'): _ADMINS + ['CLIENT'],
    ('COMPLETED', 'ARCHIVED'): _ADMINS,
}


def get_allowed_transitions(request_obj):
    """Return graph edges with the verified, already-paid revision path."""
    if request_obj.archived:
        return []
    allowed = set(get_allowed_next_states(request_obj.channel, request_obj.status))
    if _paid_revision(request_obj):
        allowed = {'REPORT_UPLOADED'}
    return list(allowed)


def _paid_revision(req):
    if req.channel != 'GENOCLAB' or req.status != 'ANALYSIS_FINISHED':
        return False
    from core.models import Invoice
    return bool(req.payment_verified_at and req.payment_verified_by_id
                and req.payment_verification_note.strip()
                and Invoice.objects.filter(request=req, cancelled_at__isnull=True,
                                           payment_status='COMPLETED').exists())


def check_role_permission(request_obj, to_status, actor) -> bool:
    """Check if the actor's role allows this transition.

    SUPER_ADMIN always passes. Transitions with no rule in ROLE_PERMISSIONS are
    denied (fail-closed); a missing rule is logged so it can be added rather
    than silently blocking a legitimate flow.
    """
    if getattr(actor, 'role', '') == 'SUPER_ADMIN':
        return True
    key = (request_obj.status, to_status)
    allowed_roles = ROLE_PERMISSIONS.get(key)
    if allowed_roles is None:
        logger.warning(
            "No ROLE_PERMISSIONS rule for transition %s -> %s; denying by default.",
            request_obj.status, to_status,
        )
        return False
    role = getattr(actor, 'role', '')
    if role in ('REQUESTER', 'CLIENT') and getattr(request_obj, 'requester_id', None) == getattr(actor, 'pk', None):
        if request_obj.channel == 'IBTIKAR':
            role = 'REQUESTER'
        elif request_obj.channel == 'GENOCLAB':
            role = 'CLIENT'
    return role in allowed_roles


def document_blocker(req, to_status):
    """Share the document gate between read-only previews and a fresh, locked transition."""
    if req.channel == 'IBTIKAR' and to_status in (
            'VALIDATION_FINANCE', 'PLATFORM_NOTE_GENERATED', 'ASSIGNED', 'ANALYSIS_STARTED', 'COMPLETED'):
        form = getattr(req, 'ibtikar_form', None)
        if form and (form.submitted_at is None or form.estimate.get('total') is None):
            return _('Le formulaire et son tarif doivent être validés avant cette étape.')
        if (form and req.service_id and req.service.code in ('EGTP-Lyoph', 'EGTP-PSM')
                and to_status in ('ASSIGNED', 'ANALYSIS_STARTED')
                and form.staff.get('technical_validation') != 'accepted'):
            return _('La compatibilité technique doit être validée par PLAGENOR.')
    if req.channel == 'GENOCLAB' and to_status in (
            'INVOICE_GENERATED', 'ASSIGNED', 'PAYMENT_PENDING', 'PAYMENT_CONFIRMED'):
        # The overview annotates all rows at once. Transitions always load a fresh request.
        active = getattr(req, 'has_active_invoice', None)
        if active is None:
            active = req.invoice_set.filter(cancelled_at__isnull=True).exists()
        if not active:
            return _('Une facture active doit être émise avant cette étape.')
    return None


def transition(request_obj, to_status, actor, notes='', force=False, *, report_key=None, report_trace=None, report_upload_sha=None):
    """
    Transition a request to a new status, recording history.
    Validates the transition against the state machine and role permissions.
    Raises InvalidTransitionError or AuthorizationError on failure.
    """
    # Lock before reading the current state. Validating a stale in-memory
    # object permits two concurrent requests to both transition from the same
    # state and create contradictory history rows.
    with transaction.atomic():
        locked = Request.objects.select_for_update().get(pk=request_obj.pk)
        old_status = locked.status
        if force and (getattr(actor, 'role', '') != 'SUPER_ADMIN' or not notes.strip()):
            raise AuthorizationError('Un forçage exige le Superadmin et une justification.')

        if locked.archived:
            raise InvalidTransitionError(_('Cette demande est rejetée ou archivée.'))
        if to_status == 'COMPLETED' and locked.requester_id and locked.requester_id != getattr(actor, 'pk', None):
            if not locked.receipt_confirmed or not locked.receipt_confirmed_at:
                raise InvalidTransitionError(_('La confirmation du destinataire est requise.'))
        if locked.channel == 'IBTIKAR':
            blocker = document_blocker(locked, to_status)
            if blocker:
                raise InvalidTransitionError(blocker)
        if not force:
            allowed = get_allowed_transitions(locked)
            if to_status not in allowed:
                raise InvalidTransitionError(
                    f"Transition {old_status} -> {to_status} non autorisée pour le canal {locked.channel}. "
                    f"États autorisés: {sorted(allowed) if allowed else 'AUCUN (état terminal)'}"
                )
            if not check_role_permission(locked, to_status, actor):
                raise AuthorizationError(
                    f"Le rôle {getattr(actor, 'role', '?')} n'est pas autorisé pour la transition "
                    f"{old_status} -> {to_status}"
                )

        if not force:
            role = getattr(actor, 'role', '')
            if not getattr(actor, 'is_active', True):
                raise AuthorizationError('Compte inactif.')
            if role in ('REQUESTER', 'CLIENT') and locked.requester_id != actor.pk:
                raise AuthorizationError('Cette demande ne vous appartient pas.')
            if role == 'MEMBER' and (not locked.assigned_to_id or locked.assigned_to.user_id != actor.pk):
                raise AuthorizationError('Cette analyse ne vous est pas assignée.')
            required = {
                'IBTIKAR_CODE_SUBMITTED': locked.ibtikar_external_code,
                'ASSIGNED': locked.assigned_to_id,
                'APPOINTMENT_PROPOSED': locked.appointment_date,
                'APPOINTMENT_CONFIRMED': locked.appointment_date,
                'ORDER_UPLOADED': locked.order_file,
                'PAYMENT_PROOF_UPLOADED': locked.payment_receipt_file,
                'REPORT_UPLOADED': locked.report_file,
                'REPORT_VALIDATED': locked.report_file,
                'SENT_TO_REQUESTER': locked.report_file,
                'SENT_TO_CLIENT': locked.report_file,
            }
            if to_status in required and not required[to_status]:
                raise InvalidTransitionError('Les données ou documents requis pour cette étape sont manquants.')

        if locked.channel == 'GENOCLAB':
            blocker = document_blocker(locked, to_status)
            if blocker:
                raise InvalidTransitionError(blocker)
        if to_status == 'QUOTE_SENT' and not (locked.quote_detail or {}).get('items'):
            raise InvalidTransitionError('Préparez les lignes du devis avant son envoi.')

        if to_status == 'PAYMENT_CONFIRMED' and (
                not locked.payment_verified_at
                or not locked.payment_verified_by_id
                or not locked.payment_verification_note.strip()):
            raise InvalidTransitionError(
                "La preuve de paiement doit être vérifiée et auditée avant confirmation.")

        # A page rendered before a revision must not authorise its replacement.
        if report_key is not None and (
                to_status in REPORT_EVENTS or (to_status == 'ANALYSIS_STARTED'
                                                and (old_status == 'REPORT_UPLOADED' or report_key))):
            if not report_key or report_key != locked.report_file.name:
                raise InvalidTransitionError(_('Le rapport a changé. Rechargez la page avant de poursuivre.'))

        locked.status = to_status
        locked.save(update_fields=['status', 'updated_at'])
        if to_status in ('REJECTED', 'ARCHIVED'):
            from erp.services.consumption import close_request_resources
            close_request_resources(actor, locked, str(_('Clôture de la demande PLAGENOR.')))
        if to_status == 'QUOTE_SENT':
            from documents.generators import generate_quote
            generate_quote(locked)

        # Capture the real balance change on the same transition, including
        # an absent declaration (NULL) or an exhausted declaration (0).
        evidence = _deduct_ibtikar_on_complete(locked, old_status, to_status)
        event = RequestHistory.objects.create(
            request=locked,
            from_status=old_status,
            to_status=to_status,
            actor=actor,
            notes=notes,
            forced=force,
            **(evidence or {}),
        )

        if not force and to_status in REPORT_EVENTS:
            record_report_evidence(locked, event, report_trace, report_upload_sha)

        # Notifications, email and document rendering are noncritical side
        # effects. Run only after the database commit so a later rollback can
        # never send a false status or generate an orphaned deliverable.
        transaction.on_commit(
            lambda: _post_commit_transition(
                locked, old_status, to_status, actor, notes, force))

    request_obj.status = locked.status
    request_obj.updated_at = locked.updated_at
    request_obj.budget_deducted = locked.budget_deducted

    return request_obj


def _post_commit_transition(request_obj, old_status, to_status, actor, notes, force):
    effects = (
        (log_workflow_transition, (request_obj, old_status, to_status, actor,
                                  {'notes': notes, 'forced': force})),
        (_send_transition_emails, (request_obj, old_status, to_status)),
        (_create_notifications, (request_obj, to_status)),
        (_auto_generate_documents, (request_obj, to_status)),
    )
    if force and to_status in REPORT_EVENTS:
        # A correction is not a review or a release. Audit only.
        effects = effects[:1]
    for effect, args in effects:
        try:
            effect(*args)
        except Exception:
            logger.exception('Post-commit effect failed for request=%s', request_obj.pk)


def force_transition(request_obj, to_status, actor, notes=''):
    """Force a request into `to_status`, bypassing the state-machine graph and
    role checks. Restricted to SUPER_ADMIN at the view layer. The target must
    still be a declared status; the move is recorded in history with
    ``forced=True``.
    """
    valid_statuses = {s for s, _ in Request.STATUS_CHOICES}
    if to_status not in valid_statuses:
        raise InvalidTransitionError(f"Statut inconnu: {to_status}")
    return transition(request_obj, to_status, actor, notes=notes, force=True)


def _create_notifications(request_obj, to_status):
    """Create in-app notifications for ALL workflow transitions."""
    try:
        from notifications.models import Notification
        from accounts.models import User

        from django.utils.translation import override
        seen = set()

        def emit(user, **kwargs):
            if user.pk in seen or not user.is_active:
                return
            seen.add(user.pk)
            with override(user.preferred_language or 'fr'):
                kwargs['message'] = f"{request_obj.display_id}: {request_obj.get_status_display()}"
                Notification.objects.create(user=user, **kwargs)

        # Notify the assigned member on relevant transitions
        if request_obj.assigned_to and to_status in (
            'ASSIGNED', 'APPOINTMENT_CONFIRMED', 'SAMPLE_RECEIVED',
            # GENOCLAB: Member should be notified of all relevant steps
            'PAYMENT_CONFIRMED',  # Member can now upload report
            'REPORT_VALIDATED',  # Admin validated the report
            'SENT_TO_CLIENT',    # Report sent to client
        ):
            emit(
                user=request_obj.assigned_to.user,
                message=f"{request_obj.display_id}: {request_obj.get_status_display()}",
                request=request_obj,
                notification_type='WORKFLOW',
            )

        # In-app notify the requester/client on EVERY workflow transition
        # so they can follow the full progress of their request. Email is
        # rationed separately to the milestones in _IMPORTANT_EMAIL_STATUSES
        # so the inbox stays uncluttered while the in-app feed stays
        # complete. Skip only purely-internal transitions that never reach
        # the user-facing pipeline.
        _SILENT_FOR_REQUESTER = {
            'REQUEST_CREATED',          # internal seed status
            'PENDING_ACCEPTANCE',       # analyst-side ack, invisible to candidate
            'ADMIN_REVIEW',             # internal validation step
        }
        if request_obj.requester and to_status not in _SILENT_FOR_REQUESTER:
            emit(
                user=request_obj.requester,
                message=f"{request_obj.display_id}: {request_obj.get_status_display()}",
                request=request_obj,
                notification_type='WORKFLOW',
            )

        # Always notify admins for important transitions
        if to_status in (
            'SUBMITTED', 'VALIDATION_FINANCE', 'IBTIKAR_CODE_SUBMITTED', 'APPOINTMENT_PROPOSED', 'APPOINTMENT_CONFIRMED', 'REPORT_UPLOADED', 'REQUEST_CREATED',
            # GENOCLAB admin-relevant states
            'QUOTE_VALIDATED_BY_CLIENT', 'QUOTE_REJECTED_BY_CLIENT', 'ORDER_UPLOADED', 'PAYMENT_PROOF_UPLOADED', 'PAYMENT_CONFIRMED',
        ):
            admins = User.objects.filter(role__in=(['SUPER_ADMIN', 'PLATFORM_ADMIN', 'FINANCE'] if to_status in ('VALIDATION_FINANCE', 'PAYMENT_PROOF_UPLOADED', 'PAYMENT_CONFIRMED') else ['SUPER_ADMIN', 'PLATFORM_ADMIN']), is_active=True)
            for admin in admins:
                emit(
                    user=admin,
                    message=f"Nouvelle action: {request_obj.display_id} → {request_obj.get_status_display()}",
                    request=request_obj,
                    notification_type='WORKFLOW',
                )
    except Exception as e:
        # Log notification errors but don't break the workflow transition
        logger.exception(
            f"Failed to create notifications for request {request_obj.display_id}: {str(e)}",
            extra={
                'request_id': str(request_obj.id),
                'request_display_id': request_obj.display_id,
                'to_status': to_status,
            }
        )


def _send_transition_emails(request_obj, old_status, to_status):
    """Send email notifications on workflow transitions.

    Routes the transition to the matching ``notifications.emails.notify_*``
    function. Backend is config-driven (console in dev, SMTP when
    ``SMTP_HOST`` is set in ``.env``). Failures never block a transition —
    they're logged and swallowed.
    """
    try:
        from notifications import emails as nem
    except Exception as exc:
        logger.exception("Unable to load email notification handlers: %s", exc)
        return

    def _safe(fn, *args, **kw):
        try:
            fn(*args, **kw)
        except Exception as exc:
            logger.exception(
                "email notification %s failed for %s (%s -> %s): %s",
                getattr(fn, '__name__', 'notify'),
                getattr(request_obj, 'display_id', '?'),
                old_status, to_status, exc,
            )

    _safe(nem.notify_staff_transition, request_obj, to_status)

    # Dedicated templates first.
    if to_status == 'ASSIGNED' and request_obj.assigned_to:
        _safe(nem.notify_assignment, request_obj, request_obj.assigned_to)
    elif to_status in ('APPOINTMENT_PROPOSED', 'APPOINTMENT_CONFIRMED'):
        _safe(nem.notify_appointment, request_obj)
    elif to_status in ('SENT_TO_REQUESTER', 'SENT_TO_CLIENT'):
        _safe(nem.notify_report_delivery, request_obj)

    # Generic status-change email so the requester/client gets a paper
    # trail of every meaningful step. Sent ON TOP of dedicated templates
    # above when the status overlaps.
    # Email is reserved for the milestones the user actually needs to act
    # on or that materially change the request's status. The in-app
    # notification ringtone fires on every transition (see
    # _create_notifications) so nothing is lost — only the inbox stays
    # uncluttered.
    _IMPORTANT_EMAIL_STATUSES = {
        # IBTIKAR — validations + handoffs + end-state
        'VALIDATION_FINANCE',         # request approved, will be billed
        'PLATFORM_NOTE_GENERATED',    # note ready, requester acts next
        'IBTIKAR_SUBMISSION_PENDING', # requester needs to submit code
        'APPOINTMENT_PROPOSED',       # requester needs to confirm
        'APPOINTMENT_CONFIRMED',      # confirmation receipt
        'SENT_TO_REQUESTER',          # report is ready to download
        'COMPLETED', 'REJECTED',      # terminal states
        # GENOCLAB — quote / payment / report milestones
        'QUOTE_SENT',                 # client must decide
        'INVOICE_GENERATED',          # client must pay
        'PAYMENT_PENDING',            # gentle nudge
        'PAYMENT_CONFIRMED',          # receipt of verified payment
        'SENT_TO_CLIENT',             # report is ready
    }
    if to_status in _IMPORTANT_EMAIL_STATUSES and to_status not in {
            'APPOINTMENT_PROPOSED', 'APPOINTMENT_CONFIRMED', 'SENT_TO_REQUESTER', 'SENT_TO_CLIENT'}:
        _safe(nem.notify_status_change, request_obj, old_status, to_status)


def _auto_generate_documents(request_obj, to_status):
    """Generate transition-owned documents after a successful commit."""
    generators = {
        'SUBMITTED': 'generate_ibtikar_form',
        'PLATFORM_NOTE_GENERATED': 'generate_platform_note',
        'SAMPLE_RECEIVED': 'generate_reception_form',
    }
    function_name = generators.get(to_status)
    if not function_name:
        return
    if to_status == 'SUBMITTED' and request_obj.channel != 'IBTIKAR':
        return
    try:
        from documents import generators as document_generators
        getattr(document_generators, function_name)(request_obj)
    except Exception as exc:
        logger.exception(
            "Document generation %s failed for %s: %s",
            function_name, request_obj.display_id, exc)


def _deduct_ibtikar_on_complete(request_obj, old_status, to_status):
    """Deduct the resolved request cost from the requester's declared
    IBTIKAR balance on the transition that marks reception as confirmed
    (REQUEST → COMPLETED on the IBTIKAR channel).

    Why this trigger and not REPORT_VALIDATED / SENT_TO_REQUESTER?
    The user's rule is: once the requester has actually received the
    report, the budget is consumed. ``confirm_receipt`` is what advances
    the request to COMPLETED — that's the moment the candidate has the
    deliverable in hand.

    The expected cost is ``budget_amount`` (the resolved cost
    captured at submission and refined into ``admin_validated_price`` if
    the admin re-priced the request). We prefer ``admin_validated_price``
    when present, fall back to ``budget_amount``, and skip silently if
    neither is set.

    Under the request lock, prior settlement evidence prevents replay even
    if the original balance was zero or missing. Historical positive flags
    remain authoritative without inferring amounts or touching old events.

    Failures here block and roll back the transition because balance, status,
    history, and the idempotency flag are one financial transaction.
    """
    if to_status != 'COMPLETED' or request_obj.channel != 'IBTIKAR':
        return
    requester = getattr(request_obj, 'requester', None)
    if requester is None:
        return
    from decimal import Decimal
    amount = (
        Decimal(request_obj.admin_validated_price)
        if getattr(request_obj, 'admin_validated_price', None) is not None
        else Decimal(request_obj.budget_amount or 0)
    )
    if amount <= 0:
        return
    if request_obj.budget_deducted or request_obj.history.filter(ibtikar_expected__isnull=False).exists():
        logger.info(
            "IBTIKAR deduction skipped for %s: settlement already recorded.",
            request_obj.display_id)
        return
    from accounts.models import User
    from core.financial import deduct_ibtikar_balance
    locked_requester = User.objects.select_for_update().get(pk=requester.pk)
    result = deduct_ibtikar_balance(
        locked_requester, amount,
        reason=f"COMPLETED:{request_obj.display_id}")
    applied = None if result['skipped'] else result['deducted']
    if applied:
        request_obj.budget_deducted = True
        request_obj.save(update_fields=['budget_deducted'])
    return {'ibtikar_expected': amount, 'ibtikar_applied': applied}
