"""Operational checks with generated stock, reservations and billing records."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import MemberProfile
from core.financial import archive_monthly_revenue, get_budget_dashboard, get_revenue_summary
from core.models import Invoice, Request, RevenueArchive, Service
from erp.models import Article, Capability, RunAllocation, RunRequirement, StockContainer, StockLot, StockMovement
from erp.services.biobank import source_samples
from erp.services.consumption import (
    confirm_run, create_run, reservation_proposal, reserve_run, save_profile, save_rule,
)
from erp.services.stock import control_container, receive_stock, reconcile_stock, reserve_stock
from erp.test_operations import OperationFixtures


@override_settings(SECURE_SSL_REDIRECT=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class OperationalStockTests(OperationFixtures, TestCase):
    def make_run(self):
        service = Service.objects.create(code='TEST-OPS', name='Prestation fictive')
        request = Request.objects.create(requester=self.outsider, service=service, status='IN_PROGRESS',
            display_id='TEST-REQ', sample_table=[{'sample_code': 'SYNTHETIC-1'}])
        profile = save_profile(self.ops, {'code': 'TEST-PROFILE', 'name': 'Test',
            'service': service, 'reference_samples': 1, 'protocol_reference': 'TEST'})
        save_rule(self.ops, profile.pk, {'article': self.liquid, 'quantity': Decimal(1500),
            'unit': self.ul, 'basis': 'PROPORTIONAL'}, expected=profile.version)
        return create_run(self.ops, request=request, profile=profile, code='TEST-RUN',
            name='Test', sample_count=1, planned_on=timezone.localdate(),
            source_keys=[source_samples(self.ops, request)[0]['key']])

    def test_receipt_quarantine_release_split_reservation_and_partial_consumption(self):
        run = self.make_run()
        source, receipt, payload = self.receive('A', quantity=2000, article=self.liquid,
            unit=self.ul, accepted=False, cold_chain_ok=False)
        self.assertEqual(receive_stock(self.admin, **payload), receipt)
        self.assertEqual((source.quantity, source.status, receipt.receipt.supplier_id),
                         (2, 'QUARANTINE', self.party.pk))
        self.assertEqual(reservation_proposal(self.ops, run)['allocations'], [])
        with self.assertRaises(ValidationError):
            reserve_stock(self.ops, source.pk, key=uuid4(), amount=1, unit=self.ml, reference='Test')
        source = control_container(self.ops, source.pk, expected=source.version, status='AVAILABLE',
                                   reason='Contrôle fictif')
        other, _, _ = self.receive('B', quantity=1, article=self.liquid, unit=self.ml,
            expires_on=timezone.localdate() + timedelta(days=5))
        rows = reservation_proposal(self.ops, run)['allocations']
        self.assertEqual([(row['label'], Decimal(row['quantity'])) for row in rows],
                         [(other.code, 1), (source.code, Decimal('0.5'))])
        reserve_run(self.ops, run.pk, expected=run.version, key=uuid4(), allocations=rows, reason='Test')
        run.refresh_from_db()
        self.assertEqual(reservation_proposal(self.ops, run), {'allocations': [], 'shortages': []})
        allocations = {row.reservation.container_id: str(row.pk) for row in
                       RunAllocation.objects.filter(requirement__run=run).select_related('reservation')}
        actuals = {allocations[other.pk]: '1', allocations[source.pk]: '0.6'}
        key = uuid4()
        with self.assertRaises(ValidationError):
            confirm_run(self.ops, run.pk, expected=run.version, key=key, actuals=actuals,
                        confirmed=True, reason='Test')
        self.assertFalse(StockMovement.objects.filter(kind='CONSUMPTION').exists())
        self.assertEqual(reconcile_stock(self.ops), [])
        actuals[allocations[source.pk]] = '0.25'
        for _ in range(2):
            confirm_run(self.ops, run.pk, expected=run.version, key=key, actuals=actuals,
                        confirmed=True, reason='Test')
        source.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((source.quantity, source.reserved, other.quantity, other.reserved),
                         (Decimal('1.75'), 0, 0, 0))
        self.assertEqual(run.consumptions.filter(movement__request=run.request).count(), 2)
        self.assertEqual(reconcile_stock(self.ops), [])

    def test_proposal_does_not_show_containers_outside_the_analyst_scope(self):
        run = self.make_run()
        member, _ = MemberProfile.objects.get_or_create(user=self.operator)
        run.request.assigned_to = member
        run.request.save(update_fields=['assigned_to'])
        container, _, _ = self.receive(article=self.liquid, unit=self.ml)
        self.grant(Capability.RESERVE_STOCK, category=self.category)
        self.assertEqual(reservation_proposal(self.operator, run)['allocations'], [])
        self.grant(Capability.RESERVE_STOCK, category=self.liquid.category, location=self.lab)
        rows = reservation_proposal(self.operator, run)['allocations']
        self.assertEqual([row['container'] for row in rows], [str(container.pk)])

    def test_reconciliation_detects_drift_in_reservation_only_without_repair(self):
        source, _, _ = self.receive()
        reservation = reserve_stock(self.ops, source.pk, key=uuid4(), amount=3, unit=self.unit,
                                    reference='TEST')
        self.assertEqual(reconcile_stock(self.ops), [])
        # Simulate an inconsistent legacy reservation; ledger and counters still agree.
        reservation.remaining = 2
        reservation.save(update_fields=['remaining'])
        errors = reconcile_stock(self.ops)
        self.assertEqual(len(errors), 1)
        self.assertEqual((errors[0]['reserved'], errors[0]['ledger_reserved'],
                          errors[0]['open_reserved']), (3, 3, 2))
        self.assertEqual(reconcile_stock(self.ops, queryset=StockContainer.objects.exclude(pk=source.pk)), [])
        self.client.force_login(self.ops)
        self.assertContains(self.client.get(reverse('erp:reconcile')), source.code)
        reservation.refresh_from_db()
        self.assertEqual(reservation.remaining, 2)

    def test_proposal_queries_are_bounded_for_many_articles_and_containers(self):
        run = self.make_run()
        articles = Article.objects.bulk_create([
            Article(code=f'ART-{i:03d}', name='Test', category=self.category, base_unit=self.unit)
            for i in range(60)])
        RunRequirement.objects.bulk_create([
            RunRequirement(run=run, article=article, quantity=2, unit=self.unit) for article in articles])
        lots = StockLot.objects.bulk_create([
            StockLot(code=f'LOT-{i}', name='Lot', article=article, manufacturer_lot=f'M-{i}',
                     status='AVAILABLE') for i, article in enumerate(articles)])
        StockContainer.objects.bulk_create([
            StockContainer(code=f'C-{i}-{j}', name='Test', lot=lot, location=self.freezer,
                           quantity=1, status='AVAILABLE')
            for i, lot in enumerate(lots) for j in range(10)])
        with CaptureQueriesContext(connection) as reads:
            result = reservation_proposal(self.ops, run)
        self.assertEqual(len(result['allocations']), 120)
        self.assertEqual(len({row['container'] for row in result['allocations']}), 120)
        self.assertEqual([row['article'] for row in result['shortages']], [self.liquid.code])
        self.assertLessEqual(len(reads), 6)


class MonthlyArchiveTests(TestCase):
    def test_late_failure_rolls_back_all_channels_and_retry_reconciles(self):
        now = timezone.localdate()
        Request.objects.create(display_id='IB-1', channel='IBTIKAR', status='COMPLETED',
                               budget_amount=Decimal('11.11'))
        Request.objects.create(display_id='IB-2', channel='IBTIKAR', status='REJECTED',
                               budget_amount=Decimal('89.99'))
        legacy = Request.objects.create(display_id='G-1', channel='GENOCLAB', billing_channel='OHB')
        Invoice.objects.create(invoice_number='INV-1', request=legacy, total_ttc=Decimal('3.20'))
        Invoice.objects.create(invoice_number='INV-2', total_ttc=Decimal('9.01'),
                               document_snapshot={'billing_channel': 'OHB'})
        Invoice.objects.create(invoice_number='INV-3', total_ttc=Decimal('1.78'))
        Invoice.objects.create(invoice_number='INV-4', total_ttc=Decimal('99.99'), cancelled_at=timezone.now())
        previous = RevenueArchive.objects.create(year=now.year, month=now.month, channel='IBTIKAR',
                                                total_revenue=1)
        write = RevenueArchive.objects.update_or_create

        def fail_on_last(**kwargs):
            if kwargs['channel'] == 'OHB':
                raise RuntimeError('Test interrupted write')
            return write(**kwargs)

        with patch.object(RevenueArchive.objects, 'update_or_create', side_effect=fail_on_last):
            with self.assertRaisesRegex(RuntimeError, 'interrupted write'):
                archive_monthly_revenue(now.month, now.year)
        previous.refresh_from_db()
        self.assertEqual((RevenueArchive.objects.count(), previous.total_revenue), (1, 1))
        with self.assertLogs('plagenor.financial', level='INFO') as logs:
            with self.captureOnCommitCallbacks(execute=True):
                archive_monthly_revenue(now.month, now.year)
                self.assertEqual(logs.output, [])
        self.assertEqual(len(logs.output), 1)
        archive_monthly_revenue(now.month, now.year)
        totals = {row.channel: (row.total_revenue, row.request_count) for row in RevenueArchive.objects.all()}
        self.assertEqual(totals, {'IBTIKAR': (Decimal('11.11'), 1), 'GENOCLAB': (Decimal('1.78'), 1),
                                  'OHB': (Decimal('12.21'), 2)})
        self.assertEqual(get_revenue_summary(), {'count': 3, 'total': 13.99})
        with self.assertNumQueries(2):
            dashboard = get_budget_dashboard()
        for channel in ('OHB', 'GENOCLAB'):
            self.assertEqual(get_revenue_summary(channel), {
                'total': float(totals[channel][0]), 'count': totals[channel][1]})
        for channel, (amount, count) in totals.items():
            self.assertEqual((dashboard[channel.lower()]['total'], dashboard[channel.lower()]['count']),
                             (float(amount), count))
