"""Read-only, paged overview. Every update still uses the decision workflow."""
from datetime import timedelta

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .authorization_views import filter_operators
from .models import EquipmentAuthorization, Location
from .permissions import require_manager
from .services.alerts import AUTHORIZATION_WARNING_DAYS, AUTHORIZATION_URGENT_DAYS
from .services.equipment_scope import scientific_equipment
from .work_forms import OperationForm


class MatrixFilter(OperationForm):
    q = forms.CharField(label=_('Opérateur'), required=False, max_length=150,
        widget=forms.SearchInput(attrs={'placeholder': _('Nom ou identifiant')}))
    device = forms.CharField(label=_('Équipement'), required=False, max_length=150,
        widget=forms.SearchInput(attrs={'placeholder': _('Nom, code ou numéro de série')}))
    location = forms.ModelChoiceField(label=_('Localisation'), required=False,
        empty_label=_('Toutes les salles'), queryset=Location.objects.filter(
            pk__in=scientific_equipment().values('location_id')).order_by('name', 'code'))
    state = forms.ChoiceField(label=_('Statut'), required=False, choices=[
        ('', _('Tous les statuts')), ('active', _('En vigueur')), ('soon', _('Échéance proche')),
        ('future', _('À venir')), ('expired', _('Expirée')), ('revoked', _('Retirée')), ('blocked', _('Inutilisable'))])


def _cell(person, device, record, today):
    usable = person.is_active and person.role == 'MEMBER' and device.active
    days = (record.valid_until - today).days if record and record.valid_until else None
    if not record:
        state, label = ('none', _('Sans habilitation')) if usable else ('blocked', _('Indisponible'))
    elif not record.active:
        state, label = 'revoked', _('Retirée')
    elif days is not None and days < 0:
        state, label = 'expired', _('Expirée')
    elif not usable:
        state, label = 'blocked', _('Inutilisable')
    elif record.granted_on > today:
        state, label = 'future', _('À venir')
    elif days is not None and days <= AUTHORIZATION_WARNING_DAYS:
        state = 'urgent' if days <= AUTHORIZATION_URGENT_DAYS else 'soon'
        label = _('Échéance proche')
    else:
        state, label = 'active', _('En vigueur')
    return {'state': state, 'label': label, 'device': device, 'record': record,
            'openable': bool(usable or record)}


@login_required
@require_GET
@never_cache
def matrix(request):
    require_manager(request.user)
    form = MatrixFilter(request.GET)
    context = {'form': form, 'days': AUTHORIZATION_WARNING_DAYS}
    if not form.is_valid():
        return render(request, 'erp/equipment_matrix.html', context, status=400)

    today = timezone.localdate()
    data = form.cleaned_data
    devices = scientific_equipment().select_related('location').order_by('name', 'code')
    if data['location']:
        devices = devices.filter(location=data['location'])
    for term in data['device'].split():
        devices = devices.filter(Q(name__icontains=term) | Q(code__icontains=term)
            | Q(name_en__icontains=term) | Q(name_ar__icontains=term) | Q(serial_number__icontains=term))

    entries = EquipmentAuthorization.objects.filter(resource__in=devices)
    people = get_user_model().objects.filter(Q(is_active=True, role='MEMBER') |
        Q(pk__in=entries.values('operator_id'))).select_related('member_profile')
    people = filter_operators(people, data['q']).order_by('last_name', 'first_name', 'pk')
    entries = entries.filter(operator__in=people)
    eligible = Q(resource__active=True, operator__is_active=True, operator__role='MEMBER')
    current = Q(active=True, granted_on__lte=today) & (Q(valid_until__isnull=True) | Q(valid_until__gte=today))
    states = {
        'active': current & eligible,
        'soon': current & eligible & Q(valid_until__lte=today + timedelta(days=AUTHORIZATION_WARNING_DAYS)),
        'future': Q(active=True, granted_on__gt=today) & eligible,
        'expired': Q(active=True, valid_until__lt=today),
        'revoked': Q(active=False),
        'blocked': Q(active=True) & (Q(valid_until__isnull=True) | Q(valid_until__gte=today)) & ~eligible,
    }
    counts = entries.aggregate(**{'n_' + k: Count('pk', filter=v) for k, v in states.items()})
    context['totals'] = {k: counts['n_' + k] for k in states}
    if data['state']:
        matches = entries.filter(states[data['state']])
        devices = devices.filter(pk__in=matches.values('resource_id'))
        people = people.filter(pk__in=matches.values('operator_id'))

    # Lead with equipment that has decisions for the selected people.
    devices = devices.annotate(has_decision=Exists(entries.filter(
        resource_id=OuterRef('pk')))).order_by('-has_decision', 'name', 'code')
    columns = Paginator(devices, 6).get_page(request.GET.get('col'))
    page = Paginator(people, 20).get_page(request.GET.get('page'))
    # Only load decisions in the visible rectangle. Do not fetch evidence blobs.
    records = {(r.operator_id, r.resource_id): r for r in EquipmentAuthorization.objects.filter(
        operator_id__in=[p.pk for p in page], resource_id__in=[d.pk for d in columns])}
    rows = [(p, [_cell(p, d, records.get((p.pk, d.pk)), today) for d in columns]) for p in page]
    if data['state']:
        for _, cells in rows:
            for cell in cells:
                key = cell['state']
                cell['dimmed'] = not ((key == data['state'] and cell['record']) or
                    (key in ('urgent', 'soon') and data['state'] in ('active', 'soon')))
    context.update(columns=columns, page=page, rows=rows, state=data['state'], today=today)
    return render(request, 'erp/equipment_matrix.html', context)
