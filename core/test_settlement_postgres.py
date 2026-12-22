"""Exercise independent PostgreSQL connections and real commit callbacks."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless

from django.db import close_old_connections, connection, transaction
from django.test import TransactionTestCase

from accounts.models import User
from core.exceptions import InvalidTransitionError
from core.models import Request, RequestHistory
from core.workflow import transition
from notifications.models import Notification


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL row locks')
class SettlementConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.owner = User.objects.create(username='settlement-owner', role='REQUESTER',
                                         ibtikar_declared_balance=Decimal('100.15'))

    def sent_request(self, reference, price='80.05'):
        return Request.objects.create(
            display_id=reference, channel='IBTIKAR', status='SENT_TO_REQUESTER',
            requester=self.owner, budget_amount=Decimal('150.00'),
            admin_validated_price=Decimal(price),
        )

    def complete_together(self, first, second):
        barrier = Barrier(2)

        def complete(request_id):
            close_old_connections()
            try:
                # Both callers see the original status and declared balance.
                request = Request.objects.select_related('requester').get(pk=request_id)
                self.assertEqual(request.status, 'SENT_TO_REQUESTER')
                notifications = Notification.objects.filter(
                    request_id=request_id, user_id=request.requester_id, notification_type='WORKFLOW')
                barrier.wait(timeout=15)
                with transaction.atomic():
                    transition(request, 'COMPLETED', request.requester)
                    self.assertFalse(notifications.exists(), 'Notification sent before commit')
                self.assertEqual(notifications.count(), 1)
                return 'completed'
            except InvalidTransitionError:
                return 'rejected'
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(complete, request.pk) for request in (first, second)]
            return [future.result(timeout=45) for future in futures]

    def assert_settled(self, request):
        request.refresh_from_db()
        self.assertEqual(request.status, 'COMPLETED')
        evidence = request.history.get()
        self.assertEqual((evidence.from_status, evidence.to_status), ('SENT_TO_REQUESTER', 'COMPLETED'))
        self.assertEqual(evidence.actor_id, self.owner.pk)
        self.assertEqual(evidence.ibtikar_expected, request.admin_validated_price)
        self.assertIsNotNone(evidence.ibtikar_applied)
        self.assertEqual(request.budget_deducted, evidence.ibtikar_applied > 0)
        self.assertEqual(Notification.objects.filter(request=request, user=self.owner).count(), 1)
        return evidence.ibtikar_applied

    def test_two_confirmations_of_one_request_commit_once(self):
        request = self.sent_request('IBK-TEST-A')
        self.assertCountEqual(self.complete_together(request, request), ['completed', 'rejected'])
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.ibtikar_declared_balance, Decimal('20.10'))
        self.assertEqual(self.assert_settled(request), Decimal('80.05'))

    def test_two_requests_share_one_balance_without_overstating_the_debit(self):
        requests = [self.sent_request('IBK-TEST-A'), self.sent_request('IBK-TEST-B')]
        self.assertEqual(self.complete_together(*requests), ['completed', 'completed'])
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.ibtikar_declared_balance, Decimal('0.00'))
        self.assertCountEqual([self.assert_settled(req) for req in requests],
                              [Decimal('80.05'), Decimal('20.10')])

    def test_exhausted_balance_records_zero_without_false_deduction_flag(self):
        requests = [self.sent_request('IBK-TEST-A', '100.15'), self.sent_request('IBK-TEST-B', '100.15')]
        self.assertEqual(self.complete_together(*requests), ['completed', 'completed'])
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.ibtikar_declared_balance, Decimal('0.00'))
        self.assertCountEqual([self.assert_settled(req) for req in requests],
                              [Decimal('100.15'), Decimal('0.00')])

    def test_outer_rollback_leaves_no_settlement_or_notification(self):
        request = self.sent_request('IBK-TEST-A')
        with transaction.atomic():
            transition(request, 'COMPLETED', self.owner)
            self.assertEqual(request.history.get().ibtikar_applied, Decimal('80.05'))
            transaction.set_rollback(True)
        self.owner.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(self.owner.ibtikar_declared_balance, Decimal('100.15'))
        self.assertEqual((request.status, request.budget_deducted), ('SENT_TO_REQUESTER', False))
        self.assertFalse(RequestHistory.objects.filter(request=request).exists())
        self.assertFalse(Notification.objects.filter(request=request).exists())
