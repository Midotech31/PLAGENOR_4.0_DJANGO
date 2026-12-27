"""Private, append-only attachments scoped to one recorded decision."""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from .common import ImmutableRecord


MAX_EVIDENCE_BYTES = 5 * 1024 * 1024


class AuthorizationEvidence(ImmutableRecord):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    authorization = models.ForeignKey(
        'erp.EquipmentAuthorization', on_delete=models.PROTECT, related_name='evidence')
    decision_version = models.PositiveIntegerField(editable=False)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title = models.CharField(max_length=160)
    size = models.PositiveIntegerField(editable=False)
    sha256 = models.CharField(max_length=64, editable=False)
    # Keep the original bytes in the same database transaction as the audit event.
    # There is no public media URL and no reliance on local ephemeral storage.
    content = models.BinaryField(editable=False)

    class Meta:
        ordering = ['-decision_version', '-created_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['authorization', 'decision_version', 'sha256'],
                name='erp_unique_decision_evidence'),
            models.CheckConstraint(
                condition=Q(decision_version__gt=0, size__gt=0, size__lte=MAX_EVIDENCE_BYTES),
                name='erp_decision_evidence_valid'),
        ]
