from hashlib import sha256
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from django.utils.translation import gettext as _

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render, get_object_or_404, redirect
from dashboard.utils import redirect_back, redirect_to_detail
from django.contrib import messages
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from accounts.models import MemberProfile
from core.models import Request, RequestHistory
from core.workflow import get_allowed_transitions, transition
from core.productivity import compute_member_productivity
from core.exceptions import InvalidTransitionError, AuthorizationError
from core.uploads import validate_upload
from dashboard.trace_annex import trace_annex
from django.core.exceptions import ValidationError
from notifications.models import Notification


def analyst_required(view_func):
    def wrapper(request, *args, **kwargs):
        if request.user.role != 'MEMBER':
            return HttpResponseForbidden()
        return view_func(request, *args, **kwargs)
    wrapper.__wrapped__ = view_func
    return login_required(wrapper)


@analyst_required
def index(request):
    try:
        profile = request.user.member_profile
    except MemberProfile.DoesNotExist:
        profile = MemberProfile.objects.create(user=request.user)

    assigned_count = Request.objects.filter(assigned_to=profile).count()
    completed_count = Request.objects.filter(
        assigned_to=profile, status__in=['COMPLETED', 'REPORT_VALIDATED', 'SENT_TO_REQUESTER', 'SENT_TO_CLIENT']
    ).count()

    # Pending tasks: waiting for analyst action
    pending_tasks = Request.objects.filter(
        assigned_to=profile,
        status='ASSIGNED', archived=False,
    ).select_related('service', 'requester').order_by('-created_at')

    # In-progress work
    in_progress = Request.objects.filter(
        assigned_to=profile, archived=False,
        status__in=[
            'APPOINTMENT_PROPOSED', 'APPOINTMENT_CONFIRMED', 'SAMPLE_RECEIVED',
            'ANALYSIS_STARTED', 'ANALYSIS_FINISHED', 'PAYMENT_CONFIRMED',
        ]
    ).select_related('service', 'requester').prefetch_related('comments').order_by('-updated_at')

    for task in in_progress:
        task.next_steps = get_allowed_transitions(task)
    in_progress_count = len(in_progress)

    # Completed history
    history = Request.objects.filter(
        assigned_to=profile,
        status__in=['COMPLETED', 'REPORT_VALIDATED', 'SENT_TO_REQUESTER', 'SENT_TO_CLIENT']
    ).select_related('service', 'requester').order_by('-updated_at')[:30]

    # Observations — read-only follow set by admin_ops. We exclude rows
    # where the member is the assignee (those already appear in pending /
    # in-progress / history) so the tab carries only the colleagues' work
    # the analyst is keeping an eye on.
    observed = Request.objects.filter(
        informed_members=profile
    ).exclude(
        assigned_to=profile,
    ).select_related(
        'service', 'requester', 'assigned_to__user',
    ).order_by('-updated_at')[:30]
    observed_count = observed.count()

    # Points and cheers
    points_history = profile.points_history.order_by('-created_at')[:10]
    cheers = profile.cheers.order_by('-created_at')[:10]

    # Productivity from engine
    productivity_data = compute_member_productivity(profile)

    # Notifications
    notifications = Notification.objects.filter(user=request.user, read=False).order_by('-created_at')[:10]

    # Ranking position among all members (sorted by productivity_score desc, total_points desc)
    all_members = list(MemberProfile.objects.order_by('-productivity_score', '-total_points').values_list('pk', flat=True))
    try:
        rank_position = all_members.index(profile.pk) + 1
    except ValueError:
        rank_position = None
    total_members_count = len(all_members)

    # Performance status label based on productivity_score
    score = profile.productivity_score
    if score >= 90:
        perf_status = {'label': 'On Fire', 'color': '#dc2626', 'bg': '#fee2e2'}
    elif score >= 75:
        perf_status = {'label': 'Very Good', 'color': '#d97706', 'bg': '#fef3c7'}
    elif score >= 55:
        perf_status = {'label': 'Good', 'color': '#059669', 'bg': '#d1fae5'}
    elif score >= 35:
        perf_status = {'label': 'Not Bad', 'color': '#0284c7', 'bg': '#dbeafe'}
    else:
        perf_status = {'label': 'Wake Up!', 'color': '#6b7280', 'bg': '#f3f4f6'}

    context = {
        'profile': profile,
        'assigned_count': assigned_count,
        'in_progress_count': in_progress_count,
        'completed_count': completed_count,
        'productivity': profile.productivity_score,
        'productivity_data': productivity_data,
        'pending_tasks': pending_tasks,
        'in_progress': in_progress,
        'history': history,
        'observed': observed,
        'observed_count': observed_count,
        'points_history': points_history,
        'cheers': cheers,
        'notifications': notifications,
        'now': timezone.now(),
        'today': timezone.localdate(),
        'rank_position': rank_position,
        'total_members_count': total_members_count,
        'perf_status': perf_status,
    }
    return render(request, 'dashboard/analyst/index.html', context)


@analyst_required
@transaction.atomic
def accept_task(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request.objects.select_for_update(), pk=pk)
    profile = request.user.member_profile
    if req.assigned_to_id != profile.pk or req.status != 'ASSIGNED' or req.archived:
        return HttpResponseForbidden()
    if req.assignment_accepted:
        return redirect_to_detail(request, req, 'dashboard:analyst')
    req.assignment_accepted = True
    req.assignment_accepted_at = timezone.now()
    req.assignment_declined = False
    req.assignment_decline_reason = ''
    req.save(update_fields=['assignment_accepted', 'assignment_accepted_at', 'assignment_declined',
                            'assignment_decline_reason', 'updated_at'])
    RequestHistory.objects.create(request=req, actor=request.user, from_status='ASSIGNED',
                                  to_status='ASSIGNED', notes='Tâche acceptée')
    messages.success(request, f"Tâche {req.display_id} acceptée.")
    return redirect_to_detail(request, req, 'dashboard:analyst')


@analyst_required
@transaction.atomic
def decline_task(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request.objects.select_for_update(), pk=pk)
    profile = request.user.member_profile
    if req.assigned_to_id != profile.pk or req.status != 'ASSIGNED' or req.archived:
        return HttpResponseForbidden()
    reason = request.POST.get('reason', '')
    # Status stays at ASSIGNED with no assignee — admin re-assigns from there.
    # We do NOT call transition() here (ASSIGNED→ASSIGNED is not a graph edge);
    # the decline is recorded explicitly in RequestHistory for the audit trail.
    req.assignment_declined = True
    req.assignment_decline_reason = reason
    req.assignment_accepted = False
    req.assignment_accepted_at = None
    req.assigned_to = None
    req.save(update_fields=['assignment_declined', 'assignment_decline_reason', 'assigned_to',
                            'assignment_accepted', 'assignment_accepted_at', 'updated_at'])
    RequestHistory.objects.create(
        request=req, from_status='ASSIGNED', to_status='ASSIGNED',
        actor=request.user,
        notes=f"Tâche déclinée par l'analyste. Raison: {reason}" if reason else "Tâche déclinée par l'analyste.",
    )
    # Notify admins so the task can be re-assigned.
    from accounts.models import User
    admins = User.objects.filter(role__in=['SUPER_ADMIN', 'PLATFORM_ADMIN'], is_active=True)
    for admin in admins:
        Notification.objects.create(
            user=admin,
            message=f"{req.display_id}: tâche déclinée par {request.user.get_full_name()} — à réassigner.",
            request=req,
            notification_type='WORKFLOW',
        )
    messages.success(request, f"Tâche {req.display_id} déclinée.")
    return redirect_back(request, 'dashboard:analyst')


@analyst_required
def workflow_action(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request, pk=pk)
    profile = request.user.member_profile
    if req.assigned_to != profile:
        return HttpResponseForbidden()
    to_status = request.POST.get('to_status', '')
    if to_status == 'REPORT_UPLOADED':
        # Only the upload view can submit a fresh file, including on revision.
        return HttpResponseForbidden()
    notes = request.POST.get('notes', '')
    try:
        transition(req, to_status, request.user, notes=notes)
        
        # For GENOCLAB: when analysis is finished, notify client to pay before report delivery
        if to_status == 'ANALYSIS_FINISHED' and req.channel == 'GENOCLAB':
            from notifications.services import notify_payment_request
            notified = notify_payment_request(req)
            if notified:
                messages.success(request, f"Demande {req.display_id} mise à jour. Le client a été notifié pour le paiement.")
            else:
                messages.success(request, f"Demande {req.display_id} mise à jour.")
        else:
            messages.success(request, f"Demande {req.display_id} mise à jour.")
            
    except (InvalidTransitionError, AuthorizationError, ValueError) as e:
        messages.error(request, str(e))
    return redirect_to_detail(request, req, 'dashboard:analyst')


@analyst_required
def suggest_appointment(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request, pk=pk)
    profile = request.user.member_profile
    if req.assigned_to != profile:
        return HttpResponseForbidden()
    from datetime import datetime
    try:
        with transaction.atomic():
            req = Request.objects.select_for_update().get(pk=pk)
            if req.archived or req.assigned_to != profile or req.status not in ('ASSIGNED', 'APPOINTMENT_PROPOSED') or req.appointment_confirmed:
                raise ValueError("Ce rendez-vous ne peut plus être modifié.")
            day = datetime.strptime(request.POST.get('appointment_date', ''), '%Y-%m-%d').date()
            if day < timezone.localdate():
                raise ValueError("Le rendez-vous doit être fixé à une date future.")
            raw_time = request.POST.get('appointment_time', '')
            clock = datetime.strptime(raw_time, '%H:%M').time() if raw_time else None
            note = request.POST.get('appointment_note', '').strip()
            changed = (req.appointment_date, req.appointment_time, req.appointment_note) != (day, clock, note)
            req.appointment_date, req.appointment_time, req.appointment_note = day, clock, note
            req.appointment_proposed_by = request.user
            req.save(update_fields=['appointment_date', 'appointment_time', 'appointment_note', 'appointment_proposed_by'])
            if req.status == 'ASSIGNED':
                transition(req, 'APPOINTMENT_PROPOSED', request.user, notes=f'RDV proposé: {day}')
            elif changed:
                from notifications.emails import notify_appointment
                transaction.on_commit(lambda: notify_appointment(req), robust=True)
        messages.success(request, f"Date de RDV proposée: {day}")
    except (ValueError, InvalidTransitionError, AuthorizationError) as exc:
        messages.error(request, str(exc))
    return redirect_to_detail(request, req, 'dashboard:analyst')


@analyst_required
def request_detail(request, pk):
    from core.models import RequestComment, Message
    req = get_object_or_404(Request, pk=pk)
    profile = request.user.member_profile
    # A previous notification or an audit event is not a current access grant.
    is_assignee = req.assigned_to_id == profile.pk
    is_observer = req.informed_members.filter(pk=profile.pk).exists()
    if not (is_assignee or is_observer):
        return HttpResponseForbidden()
    history = req.history.exclude(from_status=F('to_status')).select_related('actor').order_by('created_at')
    comments = req.comments.select_related('author').order_by('created_at')
    messages_list = Message.objects.filter(request=req).select_related('from_user', 'to_user').order_by('created_at')
    allowed = get_allowed_transitions(req) if is_assignee and not req.archived else []
    return render(request, 'dashboard/analyst/request_detail.html', {
        'req': req, 'history': history, 'comments': comments,
        'messages_list': messages_list, 'now': timezone.now(),
        'today': timezone.localdate(),
        # is_observer = True AND NOT assignee → hide every action UI.
        'is_observer': is_observer and not is_assignee,
        'is_assignee': is_assignee,
        'can_upload_report': 'REPORT_UPLOADED' in allowed,
        'can_receive_sample': 'SAMPLE_RECEIVED' in allowed,
        'can_propose_appointment': is_assignee and not req.archived and not req.appointment_confirmed
            and req.status in ('ASSIGNED', 'APPOINTMENT_PROPOSED'),
    })


@analyst_required
def accept_alt_date(request, pk):
    """Analyst accepts the requester/client's proposed alternative date."""
    if request.method != 'POST':
        return HttpResponseForbidden()
    profile = request.user.member_profile
    try:
        with transaction.atomic():
            req = get_object_or_404(Request.objects.select_for_update(), pk=pk)
            if req.assigned_to_id != profile.pk:
                return HttpResponseForbidden()
            if req.archived or req.status != 'APPOINTMENT_PROPOSED' or req.appointment_confirmed:
                raise ValueError("Ce rendez-vous ne peut plus être modifié.")
            if not req.alt_date_proposed:
                raise ValueError("Aucune date alternative à accepter.")
            if req.alt_date_proposed < timezone.localdate():
                raise ValueError("Le rendez-vous doit être fixé à une date future.")
            old_date = req.appointment_date
            req.appointment_date = req.alt_date_proposed
            req.appointment_confirmed = True
            req.appointment_confirmed_at = timezone.now()
            req.alt_date_proposed = None
            req.alt_date_note = ''
            if not req.report_token:
                req.report_token = uuid4()
            req.save(update_fields=[
                'appointment_date', 'appointment_confirmed', 'appointment_confirmed_at',
                'alt_date_proposed', 'alt_date_note', 'report_token',
            ])
            # The workflow notifies the requester once, only on commit.
            transition(
                req, 'APPOINTMENT_CONFIRMED', request.user,
                notes=f"Date alternative acceptée: {req.appointment_date.strftime('%d/%m/%Y')} (ancienne: {old_date})"
            )
    except (InvalidTransitionError, AuthorizationError, ValueError) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Date alternative acceptée. RDV confirmé le {req.appointment_date.strftime('%d/%m/%Y')}.")
    return redirect_to_detail(request, req, 'dashboard:analyst')


@analyst_required
@transaction.atomic
def decline_alt_date(request, pk):
    """Analyst declines the requester/client's proposed alternative date."""
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request.objects.select_for_update(), pk=pk)
    profile = request.user.member_profile
    if req.assigned_to != profile:
        return HttpResponseForbidden()
    if req.archived or req.status != 'APPOINTMENT_PROPOSED' or req.appointment_confirmed or not req.alt_date_proposed:
        messages.error(request, "Ce rendez-vous ne peut plus être modifié.")
        return redirect_to_detail(request, req, 'dashboard:analyst')

    decline_reason = request.POST.get('decline_reason', '')

    # Clear the proposed alternative
    req.alt_date_proposed = None
    req.alt_date_note = ''
    req.save(update_fields=['alt_date_proposed', 'alt_date_note'])

    # Log as comment
    from core.models import RequestComment
    RequestComment.objects.create(
        request=req, author=request.user,
        text=f"Date alternative refusée. {decline_reason}".strip(),
        step=req.status,
    )

    # Notify the requester/client
    if req.requester:
        msg = f"{req.display_id}: Date alternative refusée par l'analyste."
        if decline_reason:
            msg += f" Raison: {decline_reason}"
        Notification.objects.create(
            user=req.requester,
            message=msg,
            request=req,
            notification_type='WORKFLOW',
        )

    messages.success(request, "Date alternative refusée. Le demandeur en sera notifié.")
    return redirect_to_detail(request, req, 'dashboard:analyst')


@analyst_required
def upload_report(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request, pk=pk)
    profile = request.user.member_profile
    if req.assigned_to != profile:
        return HttpResponseForbidden()
    
    # For GENOCLAB: Payment must be confirmed before report upload
    if req.channel == 'GENOCLAB' and 'REPORT_UPLOADED' not in get_allowed_transitions(req):
        messages.error(request, "Le paiement doit être confirmé avant de télécharger le rapport. Le client sera notifié pour effectuer le paiement.")
        return redirect_to_detail(request, req, 'dashboard:analyst')

    if 'report_file' not in request.FILES:
        messages.error(request, "Veuillez sélectionner un fichier.")
        return redirect_to_detail(request, req, 'dashboard:analyst')
    # Whitelist report formats — same policy as the client uploads. Without
    # this, an arbitrary file (e.g. .html) would be stored and later streamed
    # inline by protected_report_media, opening a stored-XSS vector.
    try:
        validate_upload(request.FILES['report_file'], 'report')
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect_to_detail(request, req, 'dashboard:analyst')
    # Stage the file and run the transition in a single DB transaction so a
    # transition failure rolls back the report_file column (preventing a
    # saved file path with an unchanged status). The file on disk may remain
    # as an unreferenced orphan, which is acceptable; the DB row is consistent.
    upload = request.FILES['report_file']
    upload.name = 'v2-' + upload.name
    upload_sha = sha256(upload.read()).hexdigest()
    upload.seek(0)
    try:
        with transaction.atomic():
            req = Request.objects.select_for_update().get(pk=pk)
            if req.assigned_to_id != profile.pk:
                return HttpResponseForbidden()
            trace = trace_annex(req, request.POST)
            req.report_file = upload
            req.save(update_fields=['report_file'])
            transition(req, 'REPORT_UPLOADED', request.user, notes='Rapport uploadé',
                       report_trace=trace, report_upload_sha=upload_sha)
    except (OSError, BotoCoreError, ClientError):
        messages.error(request, _('Erreur réseau, veuillez réessayer.'))
        return redirect_to_detail(request, req, 'dashboard:analyst')
    except (InvalidTransitionError, AuthorizationError, ValueError) as e:
        messages.error(request, str(e))
        return redirect_to_detail(request, req, 'dashboard:analyst')
    messages.success(request, f"Rapport uploadé pour {req.display_id}.")
    return redirect_to_detail(request, req, 'dashboard:analyst')


@analyst_required
def collect_gift(request):
    """Member marks their gift as collected (physically picked up from admin)."""
    if request.method != 'POST':
        return HttpResponseForbidden()
    profile = request.user.member_profile
    if profile.gift_unlocked and not profile.gift_collected:
        profile.gift_collected = True
        profile.save(update_fields=['gift_collected'])
        messages.success(request, "Cadeau marqué comme récupéré ! Rendez-vous chez l'administrateur.")
    else:
        messages.info(request, "Aucun cadeau disponible à récupérer.")
    return redirect_back(request, 'dashboard:analyst')
