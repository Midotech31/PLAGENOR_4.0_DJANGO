"""Regression checks for the parallel dashboard entry points."""
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.exceptions import InvalidTransitionError
from core.models import Request
from core.test_ibtikar_forms import STATIC
from core.workflow import transition


@override_settings(STORAGES=STATIC, SECURE_SSL_REDIRECT=False)
class DashboardIntegrityTests(TestCase):
    def setUp(self):
        self.ops = User.objects.create_user('ops-audit', role='PLATFORM_ADMIN')
        self.owner = User.objects.create_user('owner-audit', role='REQUESTER', ibtikar_declared_balance=100)
        self.req = Request.objects.create(display_id='T-01', channel='IBTIKAR', requester=self.owner,
                                          budget_amount=60, status='SENT_TO_REQUESTER')

    def post(self, endpoint, **data):
        return self.client.post(reverse('dashboard:' + endpoint, args=[self.req.pk]), data)

    def test_no_generic_or_forced_completion_for_account_without_receipt(self):
        root = User.objects.create_user('root-audit', role='SUPER_ADMIN')
        for actor, action in ((self.ops, 'admin_transition'), (root, 'superadmin_force_transition')):
            with self.subTest(action=action):
                self.client.force_login(actor)
                self.post(action, to_status='COMPLETED', justification='Synthetic test for receipt')
                self.req.refresh_from_db()
                self.owner.refresh_from_db()
                self.assertEqual(self.req.status, 'SENT_TO_REQUESTER')
                self.assertEqual(self.owner.ibtikar_declared_balance, 100)
                self.assertFalse(self.req.history.exists())

    def test_archived_flag_invalidates_previously_loaded_request(self):
        Request.objects.filter(pk=self.req.pk).update(archived=True)
        with self.assertRaises(InvalidTransitionError):
            transition(self.req, 'COMPLETED', self.owner)
        self.assertFalse(self.req.history.exists())

    def test_cost_reason_is_preserved_in_history_and_not_in_logs(self):
        self.client.force_login(self.ops)
        self.req.status = 'VALIDATION_FINANCE'
        self.req.admin_validated_price = 0
        self.req.save()
        with self.assertLogs('plagenor.audit') as logs, self.captureOnCommitCallbacks(execute=True):
            self.post('admin_adjust_cost', admin_price='13.50', cost_justification='Private test reason')
        event = self.req.history.get()
        self.assertEqual(event.actor, self.ops)
        self.assertIn('0.00 → 13.50', event.notes)
        self.assertIn('Private test reason', event.notes)
        self.assertNotIn('Private test reason', ' '.join(logs.output))
        member = User.objects.create_user('audit-observer', role='MEMBER')
        self.req.informed_members.add(member.member_profile)
        self.client.force_login(member)
        page = self.client.get(reverse('dashboard:analyst_request_detail', args=[self.req.pk]))
        self.assertNotContains(page, 'Private test reason')

    def test_new_ibtikar_form_supersedes_legacy_cost_post_before_lock(self):
        from unittest.mock import patch
        from core.financial import parse_money
        from core.ibtikar.models import IbtikarSubmission

        self.client.force_login(self.ops)
        self.req.status = 'SUBMITTED'
        self.req.save()

        def create_form_during_validation(*args, **kwargs):
            price = parse_money(*args, **kwargs)
            # Establish a real form between the initial page check and the locked read.
            IbtikarSubmission.objects.create(request=self.req, schema_hash='a' * 64,
                                             estimate={'total': '60.00'})
            return price

        with patch('dashboard.views.admin_ops.parse_money', side_effect=create_form_during_validation):
            result = self.post('admin_adjust_cost', admin_price='50.00', cost_justification='Test justification')
        self.assertRedirects(result, reverse('ibtikar:staff', args=[self.req.pk]), fetch_redirect_response=False)
        self.req.refresh_from_db()
        self.assertIsNone(self.req.admin_validated_price)
        self.assertEqual(self.req.ibtikar_form.estimate, {'total': '60.00'})
        self.assertFalse(self.req.history.exists())

    def test_legacy_cost_after_settlement_not_editable(self):
        self.client.force_login(self.ops)
        self.req.status = 'CLOSED'
        self.req.save()
        result = self.post('admin_adjust_cost', admin_price='50.00', cost_justification='Test justification')
        self.assertEqual(result.status_code, 403)
        self.req.refresh_from_db()
        self.assertIsNone(self.req.admin_validated_price)

    def test_dashboard_code_replay_and_archive(self):
        self.client.force_login(self.owner)
        self.req.status = 'IBTIKAR_SUBMISSION_PENDING'
        self.req.save()
        for code in ('REF1', 'REF1', 'REF2'):
            self.post('requester_ibtikar_code', ibtikar_code=code)
        self.req.refresh_from_db()
        self.assertEqual((self.req.status, self.req.ibtikar_external_code), ('IBTIKAR_CODE_SUBMITTED', 'REF1'))
        self.assertEqual(self.req.history.count(), 1)
        Request.objects.filter(pk=self.req.pk).update(archived=True)
        self.post('requester_ibtikar_code', ibtikar_code='OTHER')
        self.req.refresh_from_db()
        self.assertEqual(self.req.ibtikar_external_code, 'REF1')

    def test_balance_declaration_preserves_cents_and_refuses_invalid_input(self):
        self.client.force_login(self.owner)
        url = reverse('dashboard:requester_declare_balance')
        for raw in ('NaN', 'Infinity', '12.345', '100000000000', '-1', ''):
            with self.subTest(raw=raw):
                self.assertEqual(self.client.post(url, {'declared_balance': raw}).status_code, 302)
                self.owner.refresh_from_db()
                self.assertEqual(self.owner.ibtikar_declared_balance, 100)
        self.client.post(url, {'declared_balance': '12.34'})
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.ibtikar_declared_balance, Decimal('12.34'))

    def test_draft_quote_not_visible_or_numbered_by_owner(self):
        from unittest.mock import patch
        client = User.objects.create_user('commercial-audit', role='CLIENT')
        self.client.force_login(client)
        self.req.channel = 'GENOCLAB'
        self.req.requester = client
        self.req.quote_detail = {'items': [{'label': 'UNPUBLISHED', 'quantity': 1, 'unit_price': 10}]}
        detail = reverse('dashboard:client_request_detail', args=[self.req.pk])
        download = reverse('dashboard:download_quote', args=[self.req.pk])
        for state in ('QUOTE_DRAFT', 'QUOTE_REJECTED_BY_CLIENT', 'REJECTED'):
            with self.subTest(state=state):
                self.req.status = state
                self.req.save()
                self.assertNotContains(self.client.get(detail), 'UNPUBLISHED')
                with patch('documents.generators.generate_quote') as generator:
                    self.assertEqual(self.client.get(download).status_code, 403)
                    generator.assert_not_called()
        self.req.status = 'QUOTE_SENT'
        self.req.save()
        self.assertContains(self.client.get(detail), 'UNPUBLISHED')

    def test_revision_reason_and_status_change_together(self):
        self.client.force_login(self.ops)
        self.post('admin_report_review', action='send_back', revision_notes='Stale review')
        self.req.refresh_from_db()
        self.assertFalse(self.req.admin_revision_notes)
        self.assertFalse(self.req.history.exists())

    def test_old_report_cannot_be_reused_by_generic_transition(self):
        member = User.objects.create_user('analyst-revision', role='MEMBER')
        self.req.assigned_to = member.member_profile
        self.req.report_file = 'reports/previous.pdf'
        self.req.status = 'ANALYSIS_FINISHED'
        self.req.save()
        for actor, action in [(member, 'analyst_action'), (self.ops, 'admin_transition')]:
            with self.subTest(role=actor.role):
                self.client.force_login(actor)
                self.post(action, to_status='REPORT_UPLOADED')
                self.req.refresh_from_db()
                self.assertEqual(self.req.status, 'ANALYSIS_FINISHED')
                self.assertEqual(self.req.report_file.name, 'reports/previous.pdf')

    def test_analyst_queue_follows_payment_gate(self):
        analyst = User.objects.create_user('member-audit', role='MEMBER')
        self.client.force_login(analyst)
        self.req.channel = 'GENOCLAB'
        self.req.assigned_to = analyst.member_profile
        self.req.status = 'ANALYSIS_FINISHED'
        self.req.save()
        url = reverse('dashboard:analyst')
        upload = reverse('dashboard:analyst_upload_report', args=[self.req.pk])
        page = self.client.get(url)
        self.assertNotContains(page, upload)
        self.assertContains(page, 'value="PAYMENT_PENDING"')
        self.req.status = 'PAYMENT_CONFIRMED'
        self.req.payment_verified_at = timezone.now()
        self.req.payment_verified_by = self.ops
        self.req.payment_verification_note = 'Verified test payment'
        self.req.save()
        self.assertContains(self.client.get(url), upload)
