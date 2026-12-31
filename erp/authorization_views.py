"""Manager-only equipment authorization register and decision forms."""

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods

from .models import AuditEvent, EquipmentAuthorization, PlanningResource
from .permissions import require_manager
from .services.equipment_scope import SCIENTIFIC, scientific_equipment
from .services.authorizations import decide_authorization
from .views import add_validation
from .work_forms import OperationForm


class EquipmentFilter(OperationForm):
    equipment = forms.ModelChoiceField(
        label=_('Équipement'), empty_label=_('Choisir un équipement'),
        queryset=scientific_equipment().order_by('name', 'code'),
    )
    q = forms.CharField(label=_('Rechercher un opérateur'), required=False, max_length=150,
        widget=forms.SearchInput(attrs={'placeholder': _('Nom ou identifiant')}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['equipment'].label_from_instance = lambda item: (
            f'{item.code} — {item}' if item.active else _('%(code)s — %(name)s (inactif)') % {
                'code': item.code, 'name': item})


class DecisionForm(OperationForm):
    expected = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    decision = forms.ChoiceField(choices=[('grant', 'grant'), ('revoke', 'revoke')], widget=forms.HiddenInput)
    reason = forms.CharField(label=_('Référence ou motif de la décision'), max_length=500, widget=forms.Textarea)
    valid_until = forms.DateField(label=_('Valable jusqu’au (inclus)'), required=False,
        widget=forms.DateInput(attrs={'type': 'date'}),
        help_text=_('Laissez vide si la décision ne fixe aucune échéance.'))

    def __init__(self, *args, revoke, **kwargs):
        super().__init__(*args, **kwargs)
        if revoke:
            del self.fields['valid_until']
            self.fields['reason'].label = _('Motif du retrait')

    def clean_valid_until(self):
        end = self.cleaned_data['valid_until']
        if end and end < timezone.localdate():
            raise ValidationError(_('La date de fin ne peut pas être antérieure à aujourd’hui.'))
        return end


def filter_operators(people, query):
    for term in query.split():
        number = term.removeprefix('#')
        if number.isdecimal() and len(number) <= 18:
            people = people.filter(member_profile__pk=int(number))
        else:
            people = people.filter(Q(first_name__icontains=term) | Q(last_name__icontains=term)
                | Q(first_name='', last_name='', username__icontains=term))
    return people


def _operators(equipment):
    # Keep past decisions visible and revocable after account deactivation or a role change.
    return get_user_model().objects.filter(
        Q(is_active=True, role='MEMBER') | Q(equipment_authorizations__resource=equipment)
    ).select_related('member_profile').distinct().order_by('last_name', 'first_name', 'pk')


@login_required
@require_GET
def equipment_authorizations(request):
    require_manager(request.user)
    form = EquipmentFilter(request.GET or None)
    equipment = page = None
    if form.is_valid():
        equipment = form.cleaned_data['equipment']
        people = filter_operators(_operators(equipment), form.cleaned_data['q'])
        page = Paginator(people, 25).get_page(request.GET.get('page'))
        records = {row.operator_id: row for row in equipment.operator_authorizations.filter(
            operator_id__in=[person.pk for person in page])}
        for person in page:
            person.authorization = records.get(person.pk)
    return render(request, 'erp/equipment_authorizations.html', {
        'form': form, 'equipment': equipment, 'page': page,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def equipment_decision(request, resource_id, operator_id):
    require_manager(request.user)
    equipment = get_object_or_404(PlanningResource.objects.annotate(scientific=SCIENTIFIC),
                                  pk=resource_id, kind=PlanningResource.Kind.EQUIPMENT)
    person = get_object_or_404(_operators(equipment), pk=operator_id)
    record = equipment.operator_authorizations.filter(operator=person).first()
    if not equipment.scientific and not record:
        raise Http404
    revoke = bool(record and record.active and not record.expired)
    can_decide = revoke or (equipment.scientific and equipment.active and person.is_active and person.role == 'MEMBER')
    if request.GET.get('matrix') == '1':
        query = {k: request.GET[k] for k in ('q', 'device', 'location', 'state', 'page', 'col') if k in request.GET}
        back = reverse('erp:equipment-matrix', query=query)
    elif not equipment.scientific:
        back = reverse('erp:planning-resources')
    else:
        filters = {key: request.GET[key] for key in ('q', 'page') if key in request.GET}
        back = reverse('erp:equipment-authorizations', query={'equipment': equipment.pk, **filters})
    form = DecisionForm(request.POST if request.method == 'POST' else None, revoke=revoke,
        initial={'expected': record.version if record else 0, 'decision': 'revoke' if revoke else 'grant'})
    if form.is_valid():
        values = form.cleaned_data
        try:
            decide_authorization(request.user, resource_id=resource_id, operator_id=operator_id,
                expected=values['expected'], grant=values['decision'] == 'grant',
                reason=values['reason'], valid_until=values.get('valid_until'))
        except (ValidationError, IntegrityError) as exc:
            add_validation(form, exc)
        else:
            messages.success(request, _('Habilitation retirée.') if revoke else _('Habilitation accordée.'))
            return redirect(back)
    history = AuditEvent.objects.filter(entity_type=EquipmentAuthorization._meta.label_lower,
        entity_id=record.pk).select_related('actor') if record else []
    return render(request, 'erp/equipment_decision.html', {
        'form': form, 'equipment': equipment, 'person': person, 'record': record,
        'can_decide': can_decide, 'revoke': revoke, 'back': back, 'history': history,
    }, status=400 if form.errors else 200)
