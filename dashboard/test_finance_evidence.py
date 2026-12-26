"""IBTIKAR approval and reconciliation on synthetic dossiers."""
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from core.models import Request, RequestHistory
from core.test_ibtikar_forms import STATIC


@override_settings(STORAGES=STATIC, SECURE_SSL_REDIRECT=False)
class FinanceEvidenceTests(TestCase):
    def setUp(self):
        self.finance = User.objects.create_user('finance-test', role='FINANCE')
        self.ops = User.objects.create_user('ops-test', role='PLATFORM_ADMIN')
        self.owner = User.objects.create_user('owner-test', role='REQUESTER')
        self.client.force_login(self.finance)
        self.url = reverse('dashboard:finance')

    def dossier(self, label, price=None, status='VALIDATION_FINANCE', channel='IBTIKAR'):
        return Request.objects.create(
            requester=self.owner, display_id=label, status=status, channel=channel,
            budget_amount=Decimal('100.15'), admin_validated_price=price,
        )

    def approve(self, req, **kwargs):
        response = self.client.post(reverse('dashboard:finance_validate', args=[req.pk]),
                                    {'action': 'approve', **kwargs})
        self.assertEqual(response.status_code, 302)
        req.refresh_from_db()

    def test_adjustment_matches_approval_and_keeps_original(self):
        req = self.dossier('ADJUST')
        self.client.force_login(self.ops)
        self.client.post(reverse('dashboard:admin_adjust_cost', args=[req.pk]), {
            'admin_price': '80.05', 'cost_justification': 'Correction documentée',
        })
        req.refresh_from_db()
        self.assertEqual(req.admin_validated_price, Decimal('80.05'))
        self.client.force_login(self.finance)
        page = self.client.get(self.url)
        self.approve(req, reviewed_amount='80.05')
        self.assertEqual(req.admin_validated_price, Decimal('80.05'))
        self.assertEqual(req.budget_amount, Decimal('100.15'))
        self.assertEqual(req.status, 'PLATFORM_NOTE_GENERATED')
        self.assertContains(page, 'name="reviewed_amount" value="80.05"')
        self.assertEqual(req.history.filter(actor=self.ops).count(), 1)
        self.assertIn('80.05', req.history.get(actor=self.finance).notes)

    def test_explicit_zero_survives(self):
        req = self.dossier('ZERO', Decimal('0'))
        self.approve(req, reviewed_amount='0.00')
        self.assertEqual(req.admin_validated_price, 0)
        self.assertEqual(req.status, 'PLATFORM_NOTE_GENERATED')

    def test_changed_amount_requires_new_review(self):
        for n, post in enumerate(({}, {'reviewed_amount': '100.15'})):
            req = self.dossier('STALE'+str(n), Decimal('80.05'))
            self.approve(req, **post)
            self.assertEqual(req.status, 'VALIDATION_FINANCE')
            self.assertFalse(req.history.exists())
            self.assertEqual(req.admin_validated_price, Decimal('80.05'))

    def test_wrong_channel_or_stage_has_no_financial_decision(self):
        for req in (self.dossier('OTHER', channel='GENOCLAB'),
                    self.dossier('EARLY', status='VALIDATION_PEDAGOGIQUE')):
            self.client.post(reverse('dashboard:finance_validate', args=[req.pk]),
                             {'action': 'reject', 'reason': 'Synthetic invalid state'})
            req.refresh_from_db()
            self.assertFalse(req.rejection_reason)
            self.assertFalse(req.history.exists())

    def test_distinguish_known_shortfall_unknown_and_no_record(self):
        for n, amount in enumerate(('80.05', '20.10', '0.00', None)):
            req = self.dossier('LEDGER'+str(n), status='CLOSED' if n else 'COMPLETED')
            RequestHistory.objects.create(request=req, to_status='COMPLETED',
                                          ibtikar_expected=Decimal('80.05'), ibtikar_applied=amount)
            RequestHistory.objects.create(request=req, to_status='CLOSED')
        self.dossier('LEGACY', status='COMPLETED')
        self.dossier('EXTERNAL', status='COMPLETED', channel='GENOCLAB')
        response = self.client.get(self.url)
        totals = response.context['settlements']
        self.assertEqual(totals['applied'], Decimal('100.15'))
        self.assertEqual(totals['shortfall'], Decimal('140.00'))
        self.assertEqual(totals['unknown'], 1)
        self.assertEqual(totals['unrecorded'], 1)
        self.assertContains(response, 'LEDGER1')
        self.assertContains(response, 'LEDGER2')
        self.assertContains(response, 'LEDGER3')
        self.assertNotContains(response, 'LEDGER0')
        self.assertNotContains(response, 'EXTERNAL')
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_page_two_includes_oldest_discrepancy(self):
        for n in range(21):
            req = self.dossier('MANY-%02d' % n, status='CLOSED')
            req.history.create(to_status='COMPLETED', ibtikar_expected='30.01', ibtikar_applied='0')
        page = self.client.get(self.url, {'tab': 'history', 'gap_page': 2})
        self.assertContains(page, 'MANY-00')
        self.assertNotContains(page, 'MANY-20')
        self.assertContains(page, 'tab=history&amp;gap_page=1')

    def test_late_adjustment_cannot_replace_finance_decision(self):
        req = self.dossier('LATE-COST', Decimal('80.05'))
        self.approve(req, reviewed_amount='80.05')
        self.assertEqual(req.status, 'PLATFORM_NOTE_GENERATED')
        self.client.force_login(self.ops)
        response = self.client.post(reverse('dashboard:admin_adjust_cost', args=[req.pk]), {
            'admin_price': '72.35', 'cost_justification': 'Correction fictive tardive',
        })
        req.refresh_from_db()
        self.assertEqual(req.admin_validated_price, Decimal('80.05'))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(req.budget_amount, Decimal('100.15'))
        self.assertEqual(req.history.get().actor, self.finance)

    def test_receipt_pending_cannot_be_repriced_by_old_ops_form(self):
        req = self.dossier('SENT-COST', Decimal('80.05'), status='SENT_TO_REQUESTER')
        self.client.force_login(self.ops)
        self.client.post(reverse('dashboard:admin_adjust_cost', args=[req.pk]), {
            'admin_price': '72.35', 'cost_justification': 'Correction fictive tardive',
        })
        req.refresh_from_db()
        self.assertEqual(req.admin_validated_price, Decimal('80.05'))
        self.assertFalse(req.history.exists())
