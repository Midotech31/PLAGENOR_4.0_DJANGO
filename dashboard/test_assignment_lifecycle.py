"""Regression checks for assignment decisions and request-scoped actions."""
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Technique
from core.exceptions import InvalidTransitionError
from core.models import Request, RequestHistory, Service
from erp.models import ActivitySchedule, AnalysisRun, BiologicalSample
from erp.services.biobank import receive_sample, source_samples
from erp.services.consumption import create_run, save_profile, save_rule
from erp.services.planning import create_activity
from erp.test_operations import OperationFixtures
from notifications.models import Notification


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class AssignmentLifecycleTests(OperationFixtures, TestCase):
    def setUp(self):
        self.service = Service.objects.create(code='ACL-1', name_fr='Prestation synthétique')
        self.member = self.operator.member_profile
        self.replacement = self.second.member_profile
        qualification = Technique.objects.create(name_fr='ACL-1')
        self.member.techniques.add(qualification)
        self.replacement.techniques.add(qualification)
        self.req = Request.objects.create(
            channel='IBTIKAR', status='ASSIGNED', assigned_to=self.member,
            service=self.service, display_id='ACL-JOURNEY', title='Dossier synthétique',
            sample_table=[{'sample_code': 'S-1'}],
        )
        self.client.force_login(self.ops)

    def url(self, name):
        return reverse('dashboard:' + name, args=[self.req.pk])

    def propose_alternative(self):
        self.req.status = 'APPOINTMENT_PROPOSED'
        self.req.requester = self.outsider
        self.req.appointment_date = timezone.localdate() + timedelta(days=1)
        self.req.alt_date_proposed = timezone.localdate() + timedelta(days=2)
        self.req.alt_date_note = 'Autre créneau'
        self.req.save()
        self.client.force_login(self.operator)

    def test_failed_alternative_transition_preserves_the_proposal_without_notification(self):
        self.propose_alternative()
        first, alternative = self.req.appointment_date, self.req.alt_date_proposed
        with self.captureOnCommitCallbacks(execute=True), patch(
            'dashboard.views.analyst.transition', side_effect=InvalidTransitionError('rejected')
        ) as attempt:
            self.client.post(self.url('analyst_accept_alt_date'))
        attempt.assert_called_once()
        self.req.refresh_from_db()
        self.assertFalse(self.req.appointment_confirmed)
        self.assertIsNone(self.req.appointment_confirmed_at)
        self.assertIsNone(self.req.report_token)
        self.assertEqual(self.req.appointment_date, first)
        self.assertEqual(self.req.alt_date_proposed, alternative)
        self.assertEqual(self.req.alt_date_note, 'Autre créneau')
        self.assertFalse(Notification.objects.filter(request=self.req).exists())

    def test_alternative_confirmation_notifies_requester_once(self):
        self.propose_alternative()
        alternative = self.req.alt_date_proposed
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url('analyst_accept_alt_date'))
            self.client.post(self.url('analyst_accept_alt_date'))
        self.req.refresh_from_db()
        self.assertTrue(self.req.appointment_confirmed)
        self.assertEqual(self.req.appointment_date, alternative)
        self.assertEqual(self.req.status, 'APPOINTMENT_CONFIRMED')
        self.assertIsNone(self.req.alt_date_proposed)
        self.assertEqual(Notification.objects.filter(request=self.req, user=self.outsider).count(), 1)

    def test_withdrawn_alternative_cannot_trigger_an_acceptance_or_a_decline(self):
        self.propose_alternative()
        initial = self.req.appointment_date
        Request.objects.filter(pk=self.req.pk).update(alt_date_proposed=None, alt_date_note='')
        for action in ('analyst_accept_alt_date', 'analyst_decline_alt_date'):
            with self.subTest(action=action), self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(self.url(action), {'decline_reason': 'Obsolete'})
                self.assertEqual(response.status_code, 302)
                self.req.refresh_from_db()
                self.assertEqual(self.req.status, 'APPOINTMENT_PROPOSED')
                self.assertFalse(self.req.appointment_confirmed)
                self.assertEqual(self.req.appointment_date, initial)
                self.assertFalse(self.req.comments.exists())
                self.assertFalse(self.req.history.exists())
        self.assertFalse(Notification.objects.filter(request=self.req).exists())

    def test_stale_or_expired_alternative_cannot_confirm_appointment(self):
        for status, archived, days in [('CLOSED', False, 1), ('APPOINTMENT_PROPOSED', True, 1),
                                       ('APPOINTMENT_PROPOSED', False, -1)]:
            with self.subTest(status=status, archived=archived, days=days):
                self.propose_alternative()
                self.req.status, self.req.archived = status, archived
                self.req.alt_date_proposed = timezone.localdate() + timedelta(days=days)
                self.req.save()
                self.client.post(self.url('analyst_accept_alt_date'))
                self.req.refresh_from_db()
                self.assertFalse(self.req.appointment_confirmed)
                self.assertEqual(self.req.status, status)

    def test_removed_observer_cannot_open_detail_from_an_old_notification(self):
        for action in ('add', 'remove'):
            self.client.post(self.url('admin_manage_observers'), {
                'action': action, 'member_id': self.replacement.pk})
            self.client.force_login(self.second)
            response = self.client.get(self.url('analyst_request_detail'))
            self.assertEqual(response.status_code, 200 if action == 'add' else 403)
            self.client.force_login(self.ops)
        self.assertTrue(Notification.objects.filter(request=self.req, user=self.second).exists())

    def test_read_only_observer_gets_documents_without_write_or_qr_actions(self):
        self.req.informed_members.add(self.replacement)
        self.client.force_login(self.second)
        page = self.client.get(self.url('analyst_request_detail'))
        self.assertContains(page, reverse('ibtikar:detail', args=[self.req.pk]))
        sheet = self.client.get(reverse('ibtikar:detail', args=[self.req.pk]))
        self.assertNotContains(sheet, reverse('documents:ibtikar_form', args=[self.req.pk]))
        for name in ('analyst_suggest_appointment', 'send_message'):
            with self.subTest(name=name):
                self.assertNotContains(page, self.url(name))
                data = {'message_text': 'Observer cannot send'} if name == 'send_message' else {}
                self.assertEqual(self.client.post(self.url(name), data).status_code, 403)
        self.req.status = 'ANALYSIS_FINISHED'
        self.req.report_token = uuid4()
        self.req.save()
        page = self.client.get(self.url('analyst_request_detail'))
        self.assertNotContains(page, self.url('analyst_upload_report'))
        self.assertNotContains(page, self.url('report_qr'))

    def test_confirmation_is_not_duplicated_and_does_not_create_an_appointment(self):
        self.client.force_login(self.operator)
        self.client.post(self.url('analyst_accept'))
        self.req.refresh_from_db()
        first = self.req.assignment_accepted_at
        self.assertIsNotNone(first)
        self.client.post(self.url('analyst_accept'))
        self.req.refresh_from_db()
        self.assertEqual(self.req.assignment_accepted_at, first)
        self.assertEqual(self.req.history.filter(actor=self.operator).count(), 1)
        self.assertIsNone(self.req.appointment_date)
        page = self.client.get(reverse('dashboard:analyst'))
        self.assertContains(page, self.url('analyst_request_detail'))
        self.assertNotContains(page, self.url('analyst_accept'))

    def test_decline_then_replacement_keeps_history_but_not_previous_response(self):
        self.client.force_login(self.operator)
        self.client.post(self.url('analyst_accept'))
        self.client.post(self.url('analyst_decline'), {'reason': 'Indisponibilité temporaire'})
        self.req.refresh_from_db()
        self.assertTrue(self.req.assignment_declined)
        self.assertIsNone(self.req.assigned_to_id)
        self.client.force_login(self.ops)
        self.client.post(self.url('admin_assign'), {'member_id': self.replacement.pk})
        self.req.refresh_from_db()
        self.assertEqual(self.req.assigned_to, self.replacement)
        self.assertFalse(self.req.assignment_accepted)
        self.assertIsNone(self.req.assignment_accepted_at)
        self.assertFalse(self.req.assignment_declined)
        self.assertEqual(self.req.assignment_decline_reason, '')
        self.assertTrue(self.req.history.filter(actor=self.operator, notes__contains='Indisponibilité').exists())
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(self.url('analyst_request_detail')).status_code, 403)
        self.assertEqual(self.client.post(self.url('analyst_decline')).status_code, 403)

    def test_failed_decline_keeps_assignee_workload_and_history(self):
        self.client.force_login(self.operator)
        with patch.object(Notification.objects, 'create', side_effect=RuntimeError('Synthetic failure')):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url('analyst_decline'), {'reason': 'Indisponible'})
        self.req.refresh_from_db()
        self.member.refresh_from_db()
        self.assertEqual(self.req.assigned_to_id, self.member.pk)
        self.assertEqual(self.member.current_load, 1)
        self.assertFalse(self.req.history.exists())

    def test_generic_transition_cannot_confirm_disabled_prepared_assignment(self):
        self.req.status = 'IBTIKAR_CODE_SUBMITTED'
        self.req.save()
        self.operator.is_active = False
        self.operator.save()
        page = self.client.get(self.url('admin_request_detail'))
        self.assertContains(page, f'value="{self.member.pk}" disabled')
        for name, data in [('admin_assign', {'member_id': self.member.pk}),
                           ('admin_transition', {'to_status': 'ASSIGNED'})]:
            with self.subTest(name=name):
                self.client.post(self.url(name), data)
                self.req.refresh_from_db()
                self.assertEqual(self.req.status, 'IBTIKAR_CODE_SUBMITTED')
                self.assertFalse(RequestHistory.objects.filter(request=self.req).exists())

    def test_archived_flag_blocks_assignment_and_response_despite_old_status(self):
        self.req.archived = True
        self.req.save()
        page = self.client.get(self.url('admin_request_detail'))
        self.assertNotContains(page, self.url('admin_assign'))
        self.client.post(self.url('admin_assign'), {'member_id': self.replacement.pk, 'reason': 'Absence'})
        self.req.refresh_from_db()
        self.assertEqual(self.req.assigned_to_id, self.member.pk)
        self.client.force_login(self.operator)
        for name in ('analyst_accept', 'analyst_decline'):
            self.assertEqual(self.client.post(self.url(name)).status_code, 403)

    def test_ready_request_and_appointment_follow_their_real_action_states(self):
        self.client.force_login(self.operator)
        self.req.status = 'APPOINTMENT_PROPOSED'
        self.req.appointment_date = timezone.localdate() + timedelta(days=1)
        self.req.save()
        page = self.client.get(self.url('analyst_request_detail'))
        self.assertNotContains(page, 'name="to_status" value="SAMPLE_RECEIVED"')
        self.req.status = 'APPOINTMENT_CONFIRMED'
        self.req.save()
        page = self.client.get(self.url('analyst_request_detail'))
        self.assertContains(page, 'name="to_status" value="SAMPLE_RECEIVED"')

    def test_inactive_request_has_no_new_work_links_and_rejects_direct_entry(self):
        links = [reverse('erp:sample-sources', args=[self.req.pk]),
                 reverse('erp:run-create', args=[self.req.pk]),
                 reverse('erp:activity-create') + f'?request={self.req.pk}']
        for status, archived in [('CLOSED', False), ('REJECTED', False), ('ARCHIVED', False), ('ASSIGNED', True)]:
            self.req.status, self.req.archived = status, archived
            self.req.save()
            page = self.client.get(self.url('admin_request_detail'))
            self.assertContains(page, reverse('ibtikar:detail', args=[self.req.pk]))
            for url in links:
                with self.subTest(status=status, url=url):
                    self.assertNotContains(page, url)
                    self.assertEqual(self.client.get(url).status_code, 404)
                    if url != links[0]:
                        self.assertEqual(self.client.post(url).status_code, 404)

    def test_closed_request_blocks_new_operations_even_from_stale_objects(self):
        profile = save_profile(self.ops, {'code': 'ACL-BOM', 'name': 'Profil synthétique',
                                          'service': self.service, 'reference_samples': 1,
                                          'protocol_reference': 'TEST-ONLY'})
        save_rule(self.ops, profile.pk, {'article': self.article, 'unit': self.unit,
                                         'quantity': 1, 'basis': 'PROPORTIONAL'}, expected=profile.version)
        source = source_samples(self.ops, self.req)[0]
        Request.objects.filter(pk=self.req.pk).update(status='CLOSED')
        start = timezone.now() + timedelta(days=1)
        operations = [
            (create_run, AnalysisRun, dict(profile=profile, code='ACL-RUN', name='Audit',
                sample_count=1, source_keys=[source['key']], planned_on=timezone.localdate())),
            (create_activity, ActivitySchedule, dict(key=uuid4(), kind='MEETING', title='Audit', assignee=None,
                starts_at=start, ends_at=start + timedelta(hours=1))),
            (receive_sample, BiologicalSample, dict(key=uuid4(), code='ACL-SAMPLE', amount=1,
                unit=self.ul, location=self.freezer, received_on=timezone.localdate(), reason='Audit',
                source_key=source['key'], source_fingerprint=source['fingerprint'])),
        ]
        for service, model, data in operations:
            with self.subTest(operation=service.__name__):
                with self.assertRaisesMessage(ValidationError, 'clôturée'):
                    service(self.ops, request=self.req, **data)
                self.assertFalse(model.objects.exists())
