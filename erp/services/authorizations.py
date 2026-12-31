"""Operator permissions for equipment used in the ERP schedule."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from erp.models import EquipmentAuthorization, PlanningResource
from erp.permissions import require_manager
from .equipment_scope import SCIENTIFIC
from .common import Conflict, audit, lock_tree, snapshot


@transaction.atomic
def decide_authorization(actor, *, resource_id, operator_id, expected, grant, reason, valid_until=None):
    require_manager(actor)
    reason = reason.strip()
    if not reason or len(reason) > 500:
        raise ValidationError(_('Indiquez le motif de la décision en 1 à 500 caractères.'))

    # Serialize with scheduling, resource edits and other decisions, including the first grant.
    lock_tree('planning')
    equipment = PlanningResource.objects.annotate(scientific=SCIENTIFIC).get(pk=resource_id)
    operator = get_user_model().objects.select_for_update(no_key=True).get(pk=operator_id)
    current = EquipmentAuthorization.objects.filter(resource=equipment, operator=operator).first()
    if expected != (current.version if current else 0):
        raise Conflict(_('Cet enregistrement a changé. Rechargez-le avant de réessayer.'))
    before = snapshot(current) if current else {}
    if grant:
        if not (equipment.active and equipment.scientific
                and operator.is_active and operator.role == 'MEMBER'):
            raise ValidationError(_('Sélectionnez un équipement actif et un opérateur actif.'))
        if current and current.active and not current.expired:
            raise ValidationError(_('Cette habilitation est déjà en vigueur.'))
        current = current or EquipmentAuthorization(resource=equipment, operator=operator)
        current.granted_on = timezone.localdate()
        current.valid_until = valid_until
    elif not current or not current.active or current.expired:
        raise ValidationError(_('Aucune habilitation en vigueur à retirer.'))

    current.active = grant
    current.version = expected + 1
    current.full_clean()
    current.save()
    audit(actor, current, 'equipment_granted' if grant else 'equipment_revoked', before, reason)
    return current


def missing_authorizations(person, equipment_ids, start, end):
    """Return uncovered equipment for the entire half-open slot in local time."""
    if not equipment_ids:
        return set()
    last_day = timezone.localdate(end - timedelta(microseconds=1))
    covered = EquipmentAuthorization.objects.filter(
        operator=person, operator__is_active=True, operator__role='MEMBER',
        resource_id__in=equipment_ids, active=True, granted_on__lte=timezone.localdate(start),
    ).filter(Q(valid_until__isnull=True) | Q(valid_until__gte=last_day))
    return set(equipment_ids).difference(covered.values_list('resource_id', flat=True))
