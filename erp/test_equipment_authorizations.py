"""Equipment authorizations are narrower than account, ERP and service permissions."""
from datetime import datetime, time, timedelta
import uuid

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Technique, User
from core.assignment import member_is_eligible
from core.models import Service
from erp.models import (AccessGrant, ActivitySchedule, AuditEvent, EquipmentAuthorization,
                        PlanningResource, WorkItem)
from erp.services.authorizations import decide_authorization
from erp.services.common import Conflict
from erp.services.planning import (confirm_resources, create_activity, readiness,
                                   save_resource, save_schedule)
from erp.services.work import delegate_work, transition_work


@override_settings(SECURE_SSL_REDIRECT=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class EquipmentAuthorizationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ops = User.objects.create_user('ops-test', role='PLATFORM_ADMIN')
        cls.admin = User.objects.create_user('super-test', role='SUPER_ADMIN')
        cls.member = User.objects.create_user('first-test', role='MEMBER',
                                             first_name='Alex', last_name='Example')
        cls.other = User.objects.create_user('second-test', role='MEMBER')
        cls.outsider = User.objects.create_user('client-test', role='CLIENT')
        cls.disabled = User.objects.create_user('inactive-test', role='MEMBER', is_active=False)
        cls.first = PlanningResource.objects.create(code='EQ-01', name='Device', kind='EQUIPMENT')
        cls.second = PlanningResource.objects.create(code='EQ-02', name='Device', kind='EQUIPMENT')
        cls.retired = PlanningResource.objects.create(code='EQ-03', name='Old', kind='EQUIPMENT', active=False)
        cls.room = PlanningResource.objects.create(code='LAB', name='Lab', kind='ROOM')
        cls.register = reverse('erp:equipment-authorizations')
        cls.decision = reverse('erp:equipment-decision', args=[cls.first.pk, cls.member.pk])

    def setUp(self):
        self.today = timezone.localdate()
        self.start = timezone.now()
        self.end = self.start + timedelta(hours=1)
        self.data = {'decision': 'grant', 'expected': 0, 'reason': 'QA-001'}

    def grant(self, **changes):
        values = dict(resource_id=self.first.pk, operator_id=self.member.pk,
                      grant=True, expected=0, reason='QA-001')
        return decide_authorization(self.ops, **{**values, **changes})

    def schedule(self, **changes):
        values = dict(key=uuid.uuid4(), kind='ANALYSIS', title='Activity', assignee=self.member,
                      resources=[self.first], starts_at=self.start, ends_at=self.end)
        return create_activity(self.ops, **{**values, **changes})

    def test_admin_ops_grant_withdraw_reauthorize_and_audit(self):
        self.client.force_login(self.ops)
        self.assertContains(self.client.get(reverse('dashboard:admin_ops')), self.register)
        self.assertContains(self.client.get(reverse('erp:planning-resources')), self.register)
        response = self.client.get(self.register)
        self.assertContains(response, self.second.code)
        self.assertNotContains(response, self.retired.code)
        self.assertNotContains(response, self.room.name + '</option>')
        result = self.client.get(self.register, {'equipment': self.first.pk, 'q': 'Example Alex'})
        self.assertContains(result, self.decision)
        self.assertNotContains(result, self.other.username)
        self.assertNotContains(result, self.member.username)
        number = f'#{self.member.member_profile.pk}'
        result = self.client.get(self.register, {'equipment': self.first.pk, 'q': number})
        self.assertContains(result, self.decision)
        self.assertContains(result, number)
        self.assertNotContains(result, self.other.username)
        self.assertContains(self.client.get(self.decision), 'id_valid_until')
        response = self.client.post(self.decision, self.data, follow=True)
        self.assertContains(response, 'data-decision="revoke"')
        auth = EquipmentAuthorization.objects.get()
        self.assertEqual((auth.operator, auth.resource, auth.granted_on, auth.version),
                         (self.member, self.first, self.today, 1))
        self.assertIsNone(auth.valid_until)
        self.assertFalse(AccessGrant.objects.exists())
        self.assertFalse(self.member.member_profile.techniques.exists())
        self.assertFalse(member_is_eligible(self.member.member_profile,
                                           Service.objects.create(code='QA', name='QA')))
        self.assertNotContains(self.client.get(self.decision), 'id_valid_until')
        self.client.force_login(self.admin)
        revoke = {'expected': 1, 'decision': 'revoke', 'reason': 'QA-002'}
        self.assertEqual(self.client.post(self.decision, revoke).status_code, 302)
        self.assertEqual(self.client.post(self.decision, self.data).status_code, 400)
        self.assertEqual(self.client.post(self.decision, {**self.data, 'expected': 2}).status_code, 302)
        self.assertEqual(self.client.post(self.decision, revoke).status_code, 400)
        auth.refresh_from_db()
        self.assertEqual(auth.version, 3)
        self.assertTrue(auth.active)
        events = AuditEvent.objects.filter(entity_id=auth.pk).order_by('id')
        self.assertEqual(list(events.values_list('actor', 'action', 'reason')), [
            (self.ops.pk, 'equipment_granted', 'QA-001'),
            (self.admin.pk, 'equipment_revoked', 'QA-002'),
            (self.admin.pk, 'equipment_granted', 'QA-001')])
        self.assertTrue(events[1].before['active'])
        self.assertFalse(events[1].after['active'])
        self.assertContains(self.client.get(self.decision), 'QA-002')

    def test_roles_methods_and_csrf(self):
        self.assertEqual(self.client.get(self.register).status_code, 302)
        for person in (self.member, self.outsider, User.objects.create_user('finance-test', role='FINANCE'),
                       User.objects.create_user('request-test', role='REQUESTER')):
            self.client.force_login(person)
            self.assertEqual(self.client.get(self.register).status_code, 403)
            self.assertEqual(self.client.get(self.decision).status_code, 403)
            self.assertEqual(self.client.post(self.decision, self.data).status_code, 403)
        with self.assertRaises(PermissionDenied):
            decide_authorization(self.member, operator_id=self.member.pk, resource_id=self.first.pk,
                                 expected=0, grant=True, reason='QA')
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.ops)
        self.assertEqual(client.post(self.decision, self.data).status_code, 403)
        self.assertEqual(client.get(self.decision).status_code, 200)
        self.assertEqual(client.put(self.decision).status_code, 403)
        self.client.force_login(self.ops)
        self.assertEqual(self.client.post(self.register, self.data).status_code, 405)
        self.assertFalse(EquipmentAuthorization.objects.exists())

    def test_invalid_input_does_not_create_a_record(self):
        self.client.force_login(self.ops)
        for equipment, user in ((self.room, self.member), (self.first, self.disabled),
                                (self.first, self.ops), (self.first, self.outsider)):
            url = reverse('erp:equipment-decision', args=[equipment.pk, user.pk])
            self.assertEqual(self.client.post(url, self.data).status_code, 404)
            with self.assertRaises(ValidationError):
                self.grant(operator_id=user.pk, resource_id=equipment.pk)
        inactive = reverse('erp:equipment-decision', args=[self.retired.pk, self.member.pk])
        self.assertEqual(self.client.post(inactive, self.data).status_code, 400)
        for data in ({'decision': 'revoke'}, {'decision': 'other'}, {'reason': '  '},
                     {'expected': 1}, {'valid_until': self.today - timedelta(days=1)}):
            self.assertEqual(self.client.post(self.decision, {**self.data, **data}).status_code, 400)
        with self.assertRaises(ValidationError):
            self.grant(reason=' ')
        with self.assertRaises(ValidationError):
            self.grant(valid_until=self.today - timedelta(days=1))
        self.assertFalse(EquipmentAuthorization.objects.exists())
        self.assertFalse(AuditEvent.objects.filter(action='equipment_granted').exists())

    def test_unique_pair_and_old_decision_are_protected(self):
        self.grant()
        with self.assertRaises(IntegrityError), transaction.atomic():
            EquipmentAuthorization.objects.create(operator=self.member, resource=self.first)
        with self.assertRaises(Conflict):
            self.grant()
        with self.assertRaises(ValidationError):
            self.grant(expected=1)
        with self.assertRaises(ValidationError):
            save_resource(self.ops, {'kind': 'ROOM'}, pk=self.first.pk, expected=self.first.version)
        self.assertEqual(EquipmentAuthorization.objects.count(), 1)

    def test_withdraw_after_deactivation_and_role_change(self):
        self.grant()
        self.member.role = 'FINANCE'
        self.member.save()
        with self.assertRaisesMessage(ValidationError, self.first.code):
            self.schedule()
        self.first.active = False
        self.first.save()
        self.client.force_login(self.ops)
        result = self.client.get(self.register, {'equipment': self.first.pk})
        self.assertContains(result, self.decision)
        self.assertContains(result, 'data-decision="revoke"')
        result = self.client.post(self.decision, {'expected': 1, 'reason': 'QA', 'decision': 'revoke'})
        self.assertEqual(result.status_code, 302)
        self.assertNotContains(self.client.get(self.decision), 'id_reason')
        self.assertFalse(EquipmentAuthorization.objects.get().active)

    def test_device_identity_is_independent_of_service_and_room(self):
        technique = Technique.objects.create(name_fr='QA-Service')
        self.member.member_profile.techniques.add(technique)
        with self.assertRaisesMessage(ValidationError, 'EQ-01'):
            self.schedule()
        self.grant()
        with self.assertRaisesMessage(ValidationError, 'EQ-02'):
            self.schedule(resources=[self.first, self.second, self.room])
        with self.assertRaisesMessage(ValidationError, 'EQ-01'):
            self.schedule(assignee=self.other)
        self.assertFalse(WorkItem.objects.exists())
        slot = self.schedule(resources=[self.first, self.room])
        self.assertEqual(slot.resources.count(), 2)
        self.assertTrue(self.member.member_profile.techniques.filter(pk=technique.pk).exists())
        self.assertEqual(self.member.role, 'MEMBER')

    def test_inclusive_expiry_midnight_and_renewal(self):
        midnight = timezone.make_aware(datetime.combine(self.today + timedelta(days=1), time.min))
        self.grant(valid_until=self.today)
        with self.assertRaisesMessage(ValidationError, 'EQ-01'):
            self.schedule(ends_at=midnight + timedelta(microseconds=1))
        self.schedule(ends_at=midnight)
        EquipmentAuthorization.objects.update(granted_on=self.today - timedelta(days=8),
                                              valid_until=self.today - timedelta(days=1))
        self.client.force_login(self.ops)
        response = self.client.get(self.register, {'equipment': self.first.pk})
        self.assertContains(response, 'Expirée')
        self.assertEqual(self.client.post(self.decision, {
            **self.data, 'expected': 1, 'valid_until': self.today + timedelta(days=1)
        }).status_code, 302)
        self.assertEqual(EquipmentAuthorization.objects.get().valid_until, self.today + timedelta(days=1))

    def test_delegation_rescheduling_and_start_recheck(self):
        self.grant()
        slot = self.schedule()
        work = slot.work
        with self.assertRaisesMessage(ValidationError, 'EQ-01'):
            delegate_work(self.ops, work.pk, expected=work.version, assignee=self.other, reason='QA')
        with self.assertRaisesMessage(ValidationError, 'EQ-02'):
            save_schedule(self.ops, work.pk, expected=work.version, starts_at=self.start, ends_at=self.end,
                          resources=[self.second], reason='QA')
        confirm_resources(self.member, work.pk, expected=work.version, note='QA')
        work.refresh_from_db()
        self.assertTrue(readiness(self.member, work)['ready'])
        self.grant(grant=False, expected=1)
        self.assertFalse(readiness(self.member, work)['ready'])
        with self.assertRaisesMessage(ValidationError, 'EQ-01'):
            transition_work(self.member, work.pk, expected=work.version, state='IN_PROGRESS')
        self.assertIsNone(ActivitySchedule.objects.get().actual_started_at)
        self.grant(operator_id=self.other.pk)
        work = delegate_work(self.ops, work.pk, expected=work.version, assignee=self.other, reason='QA')
        self.assertEqual(work.assignee, self.other)

    def test_unassigned_draft_does_not_authorize_an_operator(self):
        work = self.schedule(assignee=None).work
        self.assertFalse(readiness(self.ops, work)['ready'])
        with self.assertRaisesMessage(ValidationError, 'EQ-01'):
            delegate_work(self.ops, work.pk, expected=work.version, assignee=self.member)
        self.assertEqual(self.schedule(assignee=self.other, resources=[]).resources.count(), 0)
