from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db.models import F
import uuid
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render, get_object_or_404, redirect
from dashboard.utils import redirect_back, redirect_to_detail, safe_int, safe_float, confirm_appointment_flow
from django.contrib import messages
from django.utils import timezone

from core.models import Service, Request
from core.services.ibtikar import submit_ibtikar_request, get_ibtikar_request_context
from core.financial import check_ibtikar_budget
from core.exceptions import PricingConfigurationError
from core.service_eligibility import resolve_service, services_for
from notifications.models import Notification


def requester_required(view_func):
    def wrapper(request, *args, **kwargs):
        if not request.user.is_active or request.user.role not in ('CLIENT', 'REQUESTER'):
            return HttpResponseForbidden()
        return view_func(request, *args, **kwargs)
    wrapper.__wrapped__ = view_func
    return login_required(wrapper)


@requester_required
def index(request):
    my_requests = Request.objects.filter(requester=request.user)
    total = my_requests.count()
    active = my_requests.exclude(status__in=['COMPLETED', 'CLOSED', 'REJECTED', 'ARCHIVED']).count()
    completed = my_requests.filter(status__in=['COMPLETED', 'CLOSED']).count()
    rejected = my_requests.filter(status='REJECTED').count()

    # Active requests
    active_requests = my_requests.exclude(
        status__in=['COMPLETED', 'CLOSED', 'REJECTED', 'ARCHIVED']
    ).select_related('service', 'assigned_to__user').order_by('-created_at')

    # Archives
    archived = my_requests.filter(
        status__in=['COMPLETED', 'CLOSED', 'ARCHIVED']
    ).select_related('service').order_by('-updated_at')[:30]

    # Lazy backfill: any archived request with an uploaded report but
    # no report_token gets one now, so the archives table can route the
    # download through the gated /report/<token>/ view (the only path
    # that enforces the citation clause). Cheap — only fires for the
    # handful of legacy rows without a token.
    import uuid as _uuid
    for _req in archived:
        if _req.report_file and not _req.report_token:
            _req.report_token = _uuid.uuid4()
            _req.save(update_fields=['report_token'])

    # Available services for new request
    services = services_for('IBTIKAR').order_by('code')

    # Budget context from IBTIKAR service
    budget_context = get_ibtikar_request_context(request.user)

    # Notifications
    notifications = Notification.objects.filter(user=request.user, read=False).order_by('-created_at')[:10]

    context = {
        'total': total,
        'active': active,
        'completed': completed,
        'rejected': rejected,
        'active_requests': active_requests,
        'archived': archived,
        'services': services,
        'budget_context': budget_context,
        'notifications': notifications,
        'now': timezone.now(),
    }
    return render(request, 'dashboard/requester/index.html', context)


@requester_required
def request_detail(request, pk):
    req = get_object_or_404(Request, pk=pk, requester=request.user)
    if req.channel == 'GENOCLAB':
        return redirect('dashboard:client_request_detail', pk=req.pk)
    # Lazy backfill: any uploaded report needs a report_token so the
    # download passes through the gated /report/<token>/ route + citation
    # clause. Older rows (created before the token was introduced)
    # otherwise fell back to the raw /media/ URL, bypassing the gate.
    if req.report_file and not req.report_token:
        import uuid as _uuid
        req.report_token = _uuid.uuid4()
        req.save(update_fields=['report_token'])
    from core.registry import get_service_def
    yaml_def = get_service_def(req.service.code) if req.service else None

    # Build parameter labels from YAML for better display
    param_labels = {}
    if yaml_def:
        for p in yaml_def.get('parameters', []):
            param_labels[p['name']] = p.get('label', p['name'])

    # Build display-ready parameters list: [(label, value), ...]
    params_display = []
    if req.service_params:
        for key, value in req.service_params.items():
            label = param_labels.get(key, key.replace('_', ' ').title())
            params_display.append((label, value))

    # Build sample table column labels
    sample_col_labels = {}
    if yaml_def:
        st = yaml_def.get('sample_table', {})
        for col in st.get('columns', []):
            sample_col_labels[col['name']] = col.get('label', col['name'])

    # Build display-ready sample headers
    sample_headers = []
    if req.sample_table and len(req.sample_table) > 0:
        for key in req.sample_table[0].keys():
            sample_headers.append(sample_col_labels.get(key, key.replace('_', ' ').title()))

    from core.models import Message
    messages_list = Message.objects.filter(
        request=req, to_user=request.user
    ).select_related('from_user').order_by('created_at')

    # Workflow history — same view as the analyst's, so the requester
    # can follow the progress of their own request step by step.
    history = req.history.exclude(from_status=F('to_status')).select_related('actor').order_by('created_at')

    context = {
        'req': req,
        'params_display': params_display,
        'sample_headers': sample_headers,
        'messages_list': messages_list,
        'history': history,
        # Le RDV est « en attente » (donc à confirmer par le demandeur)
        # uniquement s'il a une date, n'est pas déjà confirmé, et que le
        # statut est encore au stade proposition/assignation.
        'appointment_pending': bool(
            req.appointment_date and not req.appointment_confirmed
            and req.status in ('APPOINTMENT_PROPOSED', 'ASSIGNED')
        ),
    }
    return render(request, 'dashboard/requester/request_detail.html', context)


@requester_required
def declare_ibtikar_balance(request):
    """Self-declared residual IBTIKAR balance.

    Stored on User (not on the request) so it persists across requests:
    once declared, every new request is sized against this number and
    every report-delivery deducts from it. The candidate can revise the
    figure at any time — the DGRSDT IBTIKAR budget is shared across
    multiple platforms, so the candidate is the only one who knows the
    true current residual.
    """
    if request.method != 'POST':
        return HttpResponseForbidden()
    from django.conf import settings as _s
    raw = request.POST.get('declared_balance', '').strip()
    try:
        declared = request.user._meta.get_field('ibtikar_declared_balance').clean(raw, request.user)
    except ValidationError:
        messages.error(request, "Veuillez saisir un montant valide.")
        return redirect_back(request, 'dashboard:requester')

    hard_cap = Decimal(str(_s.IBTIKAR_BUDGET_CAP))
    if declared is None or declared < 0 or declared > hard_cap:
        messages.error(
            request,
            f"Le solde déclaré doit être compris entre 0 et {hard_cap:,.0f} DA.",
        )
        return redirect_back(request, 'dashboard:requester')

    request.user.ibtikar_declared_balance = declared
    request.user.ibtikar_balance_declared_at = timezone.now()
    request.user.save(update_fields=[
        'ibtikar_declared_balance', 'ibtikar_balance_declared_at',
    ])
    messages.success(
        request,
        f"Solde IBTIKAR mis à jour : {declared:,.2f} DA. Vous pouvez maintenant soumettre votre demande.",
    )
    return redirect_back(request, 'dashboard:requester')


@requester_required
def create_request(request):
    if request.method != 'POST':
        return HttpResponseForbidden()
    service_id = request.POST.get('service_id')
    from django.core.exceptions import ValidationError
    try:
        service = resolve_service(service_id, 'IBTIKAR')
    except (ValidationError, ValueError):
        from django.http import HttpResponseBadRequest
        return HttpResponseBadRequest('Service invalide.')
    from core.ibtikar.bridge import open_legacy_submission
    return open_legacy_submission(request, service)



@requester_required
def confirm_receipt(request, pk):
    from .report import confirm_report_receipt
    return confirm_report_receipt(request, pk, 'IBTIKAR')


@requester_required
def confirm_appointment(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request, pk=pk, requester=request.user, channel='IBTIKAR')
    confirm_appointment_flow(request, req)
    return redirect_to_detail(request, req, 'dashboard:requester')


@requester_required
def suggest_alternative_date(request, pk):
    from dashboard.appointments import propose_alternative
    return propose_alternative(request, pk, 'IBTIKAR')


@requester_required
def submit_ibtikar_code(request, pk):
    """Requester submits their IBTIKAR-DGRSDT code."""
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request, pk=pk, requester=request.user, channel='IBTIKAR')
    code = request.POST.get('ibtikar_code', '').strip()
    if not code:
        messages.error(request, "Veuillez saisir votre code IBTIKAR.")
        return redirect_to_detail(request, req, 'dashboard:requester')
    from core.ibtikar.services import record_code
    try:
        record_code(req, code, request.user)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        messages.success(request, "Votre code IBTIKAR a été transmis au responsable de la plateforme.")
    return redirect_to_detail(request, req, 'dashboard:requester')


@requester_required
def rate_service(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(Request, pk=pk, requester=request.user, channel='IBTIKAR')
    rating = safe_int(request.POST.get('rating'))
    if 1 <= rating <= 5:
        req.service_rating = rating
        req.rating_comment = request.POST.get('comment', '')
        req.rated_at = timezone.now()
        req.save(update_fields=['service_rating', 'rating_comment', 'rated_at'])
        messages.success(request, "Merci pour votre évaluation.")
    else:
        messages.error(request, "Veuillez sélectionner une note entre 1 et 5.")
    return redirect_to_detail(request, req, 'dashboard:requester')
