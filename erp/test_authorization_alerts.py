"""Internal, manager-only renewal reminders. No external delivery."""
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from erp.models import (AlertAcknowledgement, AlertDigest, Capability,
                        EquipmentAuthorization, PlanningResource, WorkItem)
from erp.services.alerts import (AUTHORIZATION_EXPIRY, _authorization_alerts, acknowledge,
                                 collect_alerts, expiring_authorizations, send_digest)
from erp.services.common import Conflict
from erp.test_operations import OperationFixtures
from notifications.models import Notification


@override_settings(SECURE_SSL_REDIRECT=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class AuthorizationAlertTests(OperationFixtures, TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.filtered = reverse('erp:alerts', query={'kind': AUTHORIZATION_EXPIRY})

    def authorize(self, suffix, days, *, name='Instrument', person=None, enabled=True, **kwargs):
        device = PlanningResource.objects.create(code=f'TEST-{suffix}', kind='EQUIPMENT',
                                                 name=name, active=enabled)
        values = dict(resource=device, operator=person or self.operator,
                      granted_on=self.today - timedelta(days=50),
                      valid_until=self.today + timedelta(days=days) if days is not None else None)
        return EquipmentAuthorization.objects.create(**{**values, **kwargs})

    def test_dashboard_and_alert_center_use_the_same_live_scope(self):
        for days in (31, 30, 8, 7, 1, 0, -1, None):
            self.authorize(str(days), days)
        self.authorize('WITHDRAWN', 5, active=False)
        self.authorize('INACTIVE', 5, enabled=False)
        self.authorize('FUTURE', 5, granted_on=self.today + timedelta(days=2))
        self.authorize('OFFICE', 5, name='Printer')
        disabled = User.objects.create_user('former', role='MEMBER', is_active=False)
        self.authorize('LEFT', 5, person=disabled)
        self.authorize('ROLE', 5, person=self.admin)
        with self.assertNumQueries(1):
            self.assertEqual(expiring_authorizations().count(), 5)
        with self.assertNumQueries(1):
            self.assertEqual(len(list(_authorization_alerts(self.today))), 5)
        for manager in (self.ops, self.admin):
            self.client.force_login(manager)
            result = self.client.get(reverse('dashboard:admin_ops'))
            self.assertContains(result, reverse('erp:equipment-matrix'))
            self.assertEqual(result.context['expiring_authorization_count'], 5)
            self.assertContains(result, self.filtered)
            response = self.client.get(self.filtered)
            self.assertContains(response, 'Habilitations à échéance')
            self.assertContains(response, 'Dernier jour de validité')
            self.assertContains(response, 'J−30')
            self.assertNotContains(response, 'TEST-WITHDRAWN')
            self.assertNotContains(response, 'TEST-OFFICE')
            rows = list(response.context['page'])
            self.assertEqual([(row['code'], row['severity']) for row in rows], [
                ('TEST-0', 'HIGH'), ('TEST-1', 'HIGH'), ('TEST-7', 'HIGH'),
                ('TEST-8', 'MEDIUM'), ('TEST-30', 'MEDIUM')])
            self.assertContains(self.client.get(rows[0]['url']), 'TEST-0')
            self.assertIn(f'#{self.operator.member_profile.pk}', rows[0]['label'])
        self.assertFalse(AlertAcknowledgement.objects.exists())
        self.assertFalse(Notification.objects.exists())
        self.assertFalse(mail.outbox)

    def test_acknowledgement_is_stable_until_more_urgent_or_reissued(self):
        record = self.authorize('WINDOW', 15)
        start = collect_alerts(self.ops)['alerts'][0]
        signature = start['signature']
        first = acknowledge(self.ops, signature, reason='Suivi engagé')
        self.assertEqual(first.pk, acknowledge(self.ops, signature, reason='Vérification').pk)
        self.assertIsNone(collect_alerts(self.admin)['alerts'][0]['acknowledgement'])
        self.client.force_login(self.ops)
        self.assertNotContains(self.client.get(self.filtered + '&state=new'), 'TEST-WINDOW')
        self.assertContains(self.client.get(self.filtered), 'Suivi engagé')
        for delta, window in ((1, 30), (8, 7), (15, 0)):
            with patch('django.utils.timezone.localdate', return_value=self.today + timedelta(days=delta)):
                row = collect_alerts(self.ops)['alerts'][0]
                self.assertEqual(row['data']['values']['window'], window)
                self.assertEqual(bool(row['acknowledgement']), window == 30)
        self.assertFalse(expiring_authorizations(self.today + timedelta(days=16)).exists())
        record.version += 2
        record.save()
        self.assertNotEqual(collect_alerts(self.ops)['alerts'][0]['signature'], signature)
        with self.assertRaises(Conflict):
            acknowledge(self.ops, signature, reason='Ancienne version')
        record.active = False
        record.save()
        self.assertNotContains(self.client.get(reverse('dashboard:admin_ops')), self.filtered)
        self.assertFalse(collect_alerts(self.ops)['alerts'])

    def test_scope_cannot_be_delegated_to_an_operator(self):
        self.grant(Capability.VIEW_PLANNING)
        self.authorize('PRIVATE', 7)
        row = collect_alerts(self.admin)['alerts'][0]
        action = reverse('erp:alert-action', args=[row['signature']])
        self.client.force_login(self.operator)
        self.assertNotContains(self.client.get(reverse('erp:alerts')), 'TEST-PRIVATE')
        self.assertEqual(self.client.get(self.filtered).status_code, 403)
        self.assertEqual(self.client.get(action).status_code, 404)
        self.assertIsNone(send_digest(self.operator))
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(action), 'id_assignee')
        with self.assertRaises(PermissionDenied):
            acknowledge(self.admin, row['signature'], reason='Suivi', assignee=self.operator)
        self.assertEqual(self.client.post(action, {
            'reason': 'Suivi', 'assignee': self.operator.pk}).status_code, 302)
        self.assertFalse(WorkItem.objects.exists())
        self.assertFalse(Notification.objects.exists())

    def test_daily_internal_digest_is_deduplicated_and_badge_works_without_it(self):
        self.authorize('DIGEST', 1)
        self.assertEqual(collect_alerts(self.ops)['authorization_count'], 1)
        self.assertFalse(AlertDigest.objects.exists())
        digest = send_digest(self.ops)
        self.assertEqual(digest.pk, send_digest(self.ops).pk)
        self.assertEqual(digest.counts['HIGH'], 1)
        self.assertEqual(Notification.objects.count(), 1)
        self.assertNotIn(self.operator.username, digest.notification.message)
        self.assertFalse(mail.outbox)

    def test_missing_profile_and_focus_filter_before_limit(self):
        self.receive('OTHER', expires_on=self.today + timedelta(days=3))
        record = self.authorize('FOCUS', 20)
        self.operator.member_profile.delete()
        self.assertEqual(collect_alerts(self.ops, limit=1)['alerts'][0]['kind'], 'EXPIRY_SOON')
        data = collect_alerts(self.ops, limit=1, authorization_only=True)
        self.assertEqual(data['counts']['total'], 2)
        self.assertFalse(data['truncated'])
        self.assertEqual(data['alerts'][0]['url'], reverse('erp:equipment-decision',
                         args=[record.resource_id, self.operator.pk]))
