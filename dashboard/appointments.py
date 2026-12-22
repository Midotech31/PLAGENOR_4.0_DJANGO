"""Requester/client responses to an analyst's appointment proposal."""
from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _, override

from core.models import Request, RequestComment
from dashboard.utils import redirect_to_detail
from notifications.models import Notification


@transaction.atomic
def propose_alternative(request, pk, channel):
    if request.method != 'POST':
        return HttpResponseForbidden()
    req = get_object_or_404(
        Request.objects.select_for_update(), pk=pk, requester=request.user, channel=channel,
    )
    if (req.archived or req.status != 'APPOINTMENT_PROPOSED'
            or not req.appointment_date or req.appointment_confirmed):
        messages.error(request, _("Ce rendez-vous ne peut plus être modifié."))
        return redirect_to_detail(request, req)
    try:
        day = forms.DateField(input_formats=['%Y-%m-%d']).clean(request.POST.get('alt_date'))
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect_to_detail(request, req)
    if day < timezone.localdate():
        messages.error(request, _("Choisissez aujourd’hui ou une date ultérieure."))
        return redirect_to_detail(request, req)

    note = request.POST.get('alt_note', '')
    if (req.alt_date_proposed, req.alt_date_note) == (day, note):
        return redirect_to_detail(request, req)

    req.alt_date_proposed, req.alt_date_note = day, note
    req.save(update_fields=['alt_date_proposed', 'alt_date_note', 'updated_at'])
    RequestComment.objects.create(
        request=req, author=request.user, step=req.status,
        text=f"Date alternative proposée: {day.isoformat()}. {note}".strip(),
    )
    if req.assigned_to_id:
        analyst = req.assigned_to.user
        with override(analyst.preferred_language or 'fr'):
            Notification.objects.create(
                user=analyst, request=req, notification_type='WORKFLOW',
                message=f"{req.display_id}: {_('Date alternative proposée')} — {day:%d/%m/%Y}",
            )
    messages.success(request, f"{_('Date alternative proposée')} : {day:%d/%m/%Y}")
    return redirect_to_detail(request, req)
