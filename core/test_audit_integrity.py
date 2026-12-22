from decimal import Decimal
from unittest.mock import patch

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from core.financial import deduct_ibtikar_balance
from core.ibtikar.forms import SequenceField
from core.models import Invoice, Request, RequestHistory, RevenueArchive
from core.workflow import force_transition, transition


@override_settings(STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                             'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class AuditIntegrityTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create(username='audit-admin', is_staff=True, is_superuser=True, role='SUPER_ADMIN')
        self.owner = User.objects.create(username='audit-owner', role='REQUESTER')

    def test_admin_reads_but_cannot_rewrite_history_or_bypass_workflow(self):
        self.client.force_login(self.admin)
        obj = Request.objects.create(display_id='TEST', channel='IBTIKAR', status='SUBMITTED')
        row = RequestHistory.objects.create(request=obj, to_status=obj.status, actor=self.admin)
        req = RequestFactory().get('/')
        req.user = self.admin
        for model in (Request, RequestHistory, Invoice, RevenueArchive):
            with self.subTest(record=model.__name__):
                backend = admin.site._registry[model]
                self.assertTrue(backend.has_view_permission(req))
                self.assertFalse(backend.has_add_permission(req))
                self.assertFalse(backend.has_change_permission(req))
                self.assertFalse(backend.has_delete_permission(req))
                self.assertNotIn('delete_selected', backend.get_actions(req))
        url = reverse('admin:core_requesthistory_change', args=[row.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {'request': obj.pk, 'actor': self.admin.pk,
                                               'to_status': 'CLOSED'}).status_code, 403)
        row.refresh_from_db()
        self.assertEqual(row.to_status, 'SUBMITTED')

    def test_transition_keeps_notes_private_in_history_not_application_logs(self):
        self.admin.first_name = 'PrivateName'
        obj = Request.objects.create(display_id='LOG-01', channel='GENOCLAB', status='REQUEST_CREATED')
        with self.assertLogs('plagenor.audit') as logs, self.captureOnCommitCallbacks(execute=True):
            transition(obj, 'QUOTE_DRAFT', self.admin, notes='PrivateNote')
        self.assertEqual(obj.history.get().notes, 'PrivateNote')
        text = ' '.join(logs.output)
        self.assertIn('REQUEST_CREATED->QUOTE_DRAFT', text)
        self.assertIn(str(obj.pk), text)
        self.assertNotIn('PrivateName', text)
        self.assertNotIn('PrivateNote', text)

    def test_floor_records_only_the_actual_change(self):
        self.owner.ibtikar_declared_balance = Decimal('27.15')
        self.owner.save()
        result = deduct_ibtikar_balance(self.owner, Decimal('80.00'))
        self.assertEqual(result['deducted'], Decimal('27.15'))
        self.assertEqual(result['remaining'], 0)

    def test_non_ascii_characters_cannot_expand_into_valid_observations(self):
        for invalid in ('ß', 'ſ', 'aß', 'a\u200bc'):
            with self.subTest(value=invalid), self.assertRaises(ValidationError):
                SequenceField().clean(invalid)

    def test_balance_evidence_and_replay(self):
        for balance in (None, Decimal('0.00'), Decimal('27.15'), Decimal('105.23')):
            with self.subTest(balance=balance):
                owner = User.objects.create(username=f'test-{balance}', role='REQUESTER',
                                            ibtikar_declared_balance=balance)
                req = Request.objects.create(display_id=f'TEST-{balance}', channel='IBTIKAR',
                    status='SENT_TO_REQUESTER', requester=owner, budget_amount=80)
                transition(req, 'COMPLETED', owner)
                owner.refresh_from_db()
                self.assertEqual(req.budget_deducted, bool(balance))
                event = req.history.get()
                self.assertEqual(event.ibtikar_expected, Decimal('80.00'))
                self.assertEqual(event.ibtikar_applied, None if balance is None else min(balance, 80))
                self.assertEqual(owner.ibtikar_declared_balance, None if balance is None else max(0, balance - 80))
                owner.ibtikar_declared_balance = Decimal('300')
                owner.save()
                force_transition(req, 'SENT_TO_REQUESTER', self.admin, notes='Test reopening')
                transition(req, 'COMPLETED', owner)
                owner.refresh_from_db()
                self.assertEqual(owner.ibtikar_declared_balance, 300)
                self.assertEqual(req.history.filter(ibtikar_expected__isnull=False).count(), 1)

    def test_history_failure_rolls_back_account_and_effects(self):
        req = Request.objects.create(display_id='TEST', channel='IBTIKAR',
            status='SENT_TO_REQUESTER', requester=self.owner, budget_amount=80)
        self.owner.ibtikar_declared_balance = 100
        self.owner.save()
        with self.captureOnCommitCallbacks(execute=True) as effects:
            with patch.object(RequestHistory.objects, 'create', side_effect=RuntimeError('storage failure')):
                with self.assertRaises(RuntimeError):
                    transition(req, 'COMPLETED', self.owner)
        req.refresh_from_db()
        self.owner.refresh_from_db()
        self.assertEqual((req.status, req.budget_deducted), ('SENT_TO_REQUESTER', False))
        self.assertEqual(self.owner.ibtikar_declared_balance, 100)
        self.assertFalse(effects)
