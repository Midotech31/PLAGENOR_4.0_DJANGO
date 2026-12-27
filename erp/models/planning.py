import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .common import CodedRecord, ImmutableRecord, Record


class PlanningResource(CodedRecord):
    class Kind(models.TextChoices):
        EQUIPMENT = 'EQUIPMENT', _('Équipement')
        ROOM = 'ROOM', _('Salle')
        OTHER = 'OTHER', _('Autre ressource')

    kind = models.CharField(_('Type de ressource'), max_length=12, choices=Kind.choices)
    location = models.ForeignKey('erp.Location', on_delete=models.PROTECT, null=True, blank=True)
    serial_number = models.CharField(_('Numéro de série'), max_length=120, blank=True)
    instructions = models.TextField(_('Consignes de réservation'), blank=True)

    class Meta(CodedRecord.Meta):
        constraints = [models.UniqueConstraint(fields=['location'], condition=Q(kind='ROOM', location__isnull=False),
            name='erp_one_planning_room')]


class EquipmentAuthorization(Record):
    """One versioned decision per operator and physical resource. History lives in AuditEvent."""

    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='equipment_authorizations')
    resource = models.ForeignKey(PlanningResource, on_delete=models.PROTECT,
        related_name='operator_authorizations')
    active = models.BooleanField(default=True)
    granted_on = models.DateField(default=timezone.localdate)
    valid_until = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['resource', 'operator'], name='erp_equipment_operator_unique'),
            models.CheckConstraint(condition=Q(valid_until__isnull=True) | Q(valid_until__gte=F('granted_on')),
                name='erp_equipment_dates_valid'),
        ]

    @property
    def upcoming(self):
        return self.granted_on > timezone.localdate()

    @property
    def expired(self):
        return self.valid_until is not None and self.valid_until < timezone.localdate()


class EquipmentInventorySource(ImmutableRecord):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    resource = models.ForeignKey(
        PlanningResource,
        on_delete=models.PROTECT,
        related_name='inventory_sources',
        limit_choices_to={'kind': PlanningResource.Kind.EQUIPMENT},
        verbose_name=_('Équipement'),
    )
    source_record = models.OneToOneField(
        'erp.LegacyInventoryRecord',
        on_delete=models.PROTECT,
        related_name='equipment_inventory_source',
        verbose_name=_('Ligne source de l’inventaire'),
    )
    source_designation = models.CharField(_('Désignation source'), max_length=255, blank=True)
    model = models.CharField(_('Modèle'), max_length=255, blank=True)
    reference = models.CharField(_('Référence'), max_length=255, blank=True)
    source_serial_number = models.CharField(_('Numéro de série source'), max_length=120, blank=True)
    source_quantity = models.PositiveIntegerField(_('Quantité déclarée dans la source'))
    source_file = models.CharField(_('Fichier source'), max_length=255)
    source_row = models.CharField(_('Ligne source'), max_length=64, blank=True)
    source_room = models.CharField(_('Salle source'), max_length=32, blank=True)
    source_fingerprint = models.CharField(_('Empreinte source'), max_length=64)

    class Meta:
        indexes = [
            models.Index(fields=['source_file', 'source_row']),
            models.Index(fields=['source_room']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(source_quantity__gte=1),
                name='erp_equipment_inventory_source_qty_positive',
            ),
        ]


class ActivitySchedule(Record):
    work = models.OneToOneField('erp.WorkItem', on_delete=models.PROTECT, related_name='schedule')
    starts_at = models.DateTimeField(_('Début prévu'))
    ends_at = models.DateTimeField(_('Fin prévue'))
    resources = models.ManyToManyField(PlanningResource, blank=True, related_name='schedules')
    request = models.ForeignKey('core.Request', on_delete=models.PROTECT, null=True, blank=True, related_name='planned_activities')
    run = models.OneToOneField('erp.AnalysisRun', on_delete=models.PROTECT, null=True, blank=True, related_name='schedule')
    resource_check_note = models.TextField(_('Vérification des ressources'), blank=True)
    resources_checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    resources_checked_at = models.DateTimeField(null=True, blank=True)
    creation_key = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    creation_hash = models.CharField(max_length=64, blank=True, editable=False)
    actual_started_at = models.DateTimeField(null=True, blank=True, editable=False)
    actual_finished_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ['starts_at', 'work__title']
        indexes = [models.Index(fields=['starts_at', 'ends_at'])]
        constraints = [models.CheckConstraint(condition=Q(ends_at__gt=F('starts_at')), name='erp_activity_positive_interval')]


class ActivityDependency(Record):
    work = models.ForeignKey('erp.WorkItem', on_delete=models.PROTECT, related_name='prerequisites')
    prerequisite = models.ForeignKey('erp.WorkItem', on_delete=models.PROTECT, related_name='successors')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['work', 'prerequisite'], name='erp_unique_activity_dependency'),
            models.CheckConstraint(condition=~Q(work=F('prerequisite')), name='erp_dependency_not_self')]


class AvailabilityBlock(Record):
    resource = models.ForeignKey(PlanningResource, on_delete=models.PROTECT, null=True, blank=True, related_name='unavailability')
    member = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='planning_unavailability')
    starts_at = models.DateTimeField(_('Début d’indisponibilité'))
    ends_at = models.DateTimeField(_('Fin d’indisponibilité'))
    reason = models.CharField(_('Motif'), max_length=500)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')

    class Meta:
        ordering = ['starts_at']
        constraints = [models.CheckConstraint(condition=Q(ends_at__gt=F('starts_at')), name='erp_unavailability_interval'),
            models.CheckConstraint(condition=(Q(resource__isnull=False, member__isnull=True) |
                Q(resource__isnull=True, member__isnull=False)), name='erp_unavailability_one_target')]
        indexes = [models.Index(fields=['starts_at', 'ends_at', 'active'])]
