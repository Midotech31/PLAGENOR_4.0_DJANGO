"""Cross-ledger regressions: reservations, immutable run consumption and stock control."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
import uuid

from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from accounts.models import MemberProfile
from core.models import Request, Service
from erp.models import Capability, RunAllocation, StockContainer, StockMovement
from erp.services.biobank import source_samples
from erp.services.consumption import (
    cancel_run, close_request_resources, confirm_run, create_run, reservation_proposal,
    reserve_run, save_profile, save_rule,
)
from erp.services.reports import report
from erp.services.stock import (
    control_container, control_lot, reconcile_stock, release_stock, remove_stock,
    reserve_stock, reverse_stock, transfer_stock,
)
from erp.services.storage import save_location
from erp.stock_forms import RemoveForm
from erp.test_operations import OperationFixtures
from erp.tests import fixtures


@override_settings(SECURE_SSL_REDIRECT=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class RunStockIntegrityTests(OperationFixtures, TestCase):
    def setUp(self):
        service = Service.objects.create(code='TEST-INV', name='Prestation de test')
        member, _ = MemberProfile.objects.get_or_create(user=self.operator)
        self.req = Request.objects.create(requester=self.outsider, assigned_to=member,
            service=service, title='Commande test', status='ANALYSIS_STARTED',
            display_id='IBK-TEST-LEDGER', channel='IBTIKAR',
            sample_table=[{'sample_code': 'SYNTHETIC-01'}])
        self.source, _, _ = self.receive()

    def allocate(self):
        profile = save_profile(self.ops, {'code': 'TEST-BOM', 'name': 'Nomenclature test',
            'service': self.req.service, 'reference_samples': 1, 'protocol_reference': 'TEST-01'})
        save_rule(self.ops, profile.pk, {'article': self.article, 'quantity': Decimal(2),
            'unit': self.unit, 'basis': 'PROPORTIONAL'}, expected=profile.version)
        run = create_run(self.ops, request=self.req, profile=profile, code='RUN-TEST',
            name='Série de test', sample_count=1, planned_on=timezone.localdate(),
            source_keys=[source_samples(self.ops, self.req)[0]['key']])
        reserve_run(self.ops, run.pk, expected=run.version, key=uuid.uuid4(),
            allocations=reservation_proposal(self.ops, run)['allocations'], reason='Test')
        run.refresh_from_db()
        return run, RunAllocation.objects.get(requirement__run=run)

    def test_run_allocation_cannot_be_consumed_outside_confirmation(self):
        run, allocation = self.allocate()
        key = uuid.uuid4()
        with self.assertRaises(ValidationError):
            remove_stock(self.ops, self.source.pk, amount=1, unit=self.unit, key=key,
                request=self.req, reservation=allocation.reservation)
        self.assertFalse(StockMovement.objects.filter(key=key).exists())
        self.source.refresh_from_db()
        self.assertEqual((self.source.quantity, self.source.reserved), (10, 2))
        self.assertEqual(reconcile_stock(self.ops), [])
        self.assertFalse(run.consumptions.exists())

    def test_run_link_and_description_respect_request_access(self):
        run, allocation = self.allocate()
        form = RemoveForm(user=self.ops, container=self.source)
        self.assertNotIn(allocation.reservation, form.fields['reservation'].queryset)
        self.client.force_login(self.ops)
        url = reverse('erp:stock-detail', args=[self.source.pk])
        self.assertContains(self.client.get(url), reverse('erp:run-detail', args=[run.pk]))
        self.grant(Capability.RESERVE_STOCK, user=self.second)
        self.client.force_login(self.second)
        response = self.client.get(url)
        self.assertNotContains(response, run.code)
        self.assertNotContains(response, reverse('erp:run-detail', args=[run.pk]))
        self.assertNotContains(response, reverse('erp:reservation-release', args=[allocation.reservation_id]))
        url = reverse('erp:reservation-release', args=[allocation.reservation_id])
        self.assertEqual(self.client.post(url, {'reason': 'Test', 'key': uuid.uuid4()}).status_code, 404)
        allocation.reservation.refresh_from_db()
        self.assertEqual(allocation.reservation.remaining, 2)

    def test_ledger_shows_amount_not_unrelated_request_or_private_reason(self):
        self.grant(Capability.VIEW_STOCK, user=self.second)
        reason = 'PRIVATE-TEST-OBSERVATION'
        remove_stock(self.ops, self.source.pk, amount=2, unit=self.unit, key=uuid.uuid4(),
            request=self.req, kind='LOSS', reason=reason)
        detail = reverse('erp:stock-detail', args=[self.source.pk])
        for user, visible in ((self.ops, True), (self.second, False)):
            self.client.force_login(user)
            response = self.client.get(detail)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(reason in response.content.decode(), visible)
            for kind in ('MOVEMENTS', 'LOSSES'):
                with self.subTest(kind=kind, visible=visible):
                    data = report(user, kind, {})
                    row = data.serialize(data.queryset.get(movement__kind='LOSS'))
                    self.assertEqual(row[5], -2)
                    self.assertEqual(row[9], self.req.display_id if visible else '')
                    self.assertEqual(row[11], reason if visible else '')
                    filtered = report(user, kind, {'q': self.req.display_id})
                    self.assertEqual(filtered.queryset.exists(), visible)

    def test_manual_release_invalidates_run_form_once_and_can_be_replaced(self):
        run, allocation = self.allocate()
        prior = run.version
        key = uuid.uuid4()
        for _ in range(2):
            release_stock(self.ops, allocation.reservation_id, key=key, reason='Correction')
        run.refresh_from_db()
        self.assertEqual((run.status, run.version), ('PLANNED', prior + 1))
        proposed = reservation_proposal(self.ops, run)['allocations']
        with self.assertRaises(ValidationError):
            reserve_run(self.ops, run.pk, expected=prior, key=uuid.uuid4(),
                allocations=proposed, reason='Ancien formulaire')
        reserve_run(self.ops, run.pk, expected=run.version, key=uuid.uuid4(),
            allocations=proposed, reason='Nouvelle réservation')
        run.refresh_from_db()
        cancel_run(self.ops, run.pk, expected=run.version, key=uuid.uuid4(), reason='Report')
        self.source.refresh_from_db()
        self.assertEqual((self.source.quantity, self.source.reserved), (10, 0))
        self.assertEqual(reconcile_stock(self.ops), [])

    def test_run_consumption_cannot_be_undone_only_in_stock(self):
        run, allocation = self.allocate()
        confirm_run(self.ops, run.pk, expected=run.version, key=uuid.uuid4(),
            actuals={str(allocation.pk): '2'}, reason='Consommation confirmée', confirmed=True)
        consumption = run.consumptions.get()
        self.client.force_login(self.ops)
        response = self.client.post(reverse('erp:movement-reverse', args=[consumption.movement_id]),
            {'key': uuid.uuid4(), 'reason': 'Erreur signalée'})
        self.assertEqual(response.status_code, 400)
        run.refresh_from_db()
        self.source.refresh_from_db()
        self.assertEqual(run.status, 'COMPLETED')
        self.assertEqual((self.source.quantity, self.source.reserved, consumption.quantity), (8, 0, 2))
        self.assertFalse(StockMovement.objects.filter(reverses=consumption.movement).exists())
        self.assertEqual(reconcile_stock(self.ops), [])

    def test_closed_request_refuses_new_stock_or_restored_reservation(self):
        reservation = reserve_stock(self.ops, self.source.pk, key=uuid.uuid4(), amount=2,
            unit=self.unit, reference='Test', request=self.req)
        consumed = remove_stock(self.ops, self.source.pk, amount=2, unit=self.unit, key=uuid.uuid4(),
            request=self.req, reservation=reservation)
        Request.objects.filter(pk=self.req.pk).update(status='CLOSED')
        form = RemoveForm(user=self.ops, container=self.source)
        with self.subTest(path='selector'):
            self.assertNotIn(self.req, form.fields['request'].queryset)
        with self.subTest(path='reverse'), self.assertRaises(ValidationError):
            reverse_stock(self.ops, consumed.pk, key=uuid.uuid4(), reason='Correction')
        with self.subTest(path='new'), self.assertRaises(ValidationError):
            reserve_stock(self.ops, self.source.pk, key=uuid.uuid4(), amount=1,
                          unit=self.unit, reference='New', request=self.req)
        with self.subTest(path='debit'), self.assertRaises(ValidationError):
            remove_stock(self.ops, self.source.pk, amount=1, unit=self.unit, key=uuid.uuid4(), request=self.req)
        reservation.refresh_from_db()
        self.source.refresh_from_db()
        self.assertEqual((reservation.remaining, self.source.reserved, self.source.quantity), (0, 0, 8))
        self.assertEqual(reconcile_stock(self.ops), [])

    def test_reversal_cannot_restore_a_reservation_after_request_closure(self):
        reservation = reserve_stock(self.ops, self.source.pk, key=uuid.uuid4(), amount=2,
            unit=self.unit, reference='Projet', request=self.req)
        consumed = remove_stock(self.ops, self.source.pk, amount=2, unit=self.unit, key=uuid.uuid4(),
            request=self.req, reservation=reservation)
        self.req.archived = True
        self.req.save(update_fields=['archived'])
        close_request_resources(self.ops, self.req, 'Archivage')
        with self.assertRaises(ValidationError):
            reverse_stock(self.ops, consumed.pk, key=uuid.uuid4(), reason='Correction')
        reservation.refresh_from_db()
        self.source.refresh_from_db()
        self.assertEqual((reservation.remaining, self.source.reserved, self.source.quantity), (0, 0, 8))
        self.assertEqual(reconcile_stock(self.ops), [])

    def test_blocked_reservation_is_not_supply_in_new_proposal(self):
        run, _ = self.allocate()
        # A usable reservation already covers the entire need. Reopening the
        # proposal must neither allocate it twice nor raise a purchase need.
        self.assertEqual(reservation_proposal(self.ops, run), {'allocations': [], 'shortages': []})
        control_lot(self.ops, self.source.lot_id, expected=self.source.lot.version,
            status='RECALLED', reason='Rappel du fournisseur')
        proposal = reservation_proposal(self.ops, run)
        self.assertEqual(len(proposal['shortages']), 1)
        self.assertEqual(Decimal(proposal['shortages'][0]['quantity']), 2)
        replacement, _, _ = self.receive('REPLACEMENT')
        rows = reservation_proposal(self.ops, run)['allocations']
        self.assertEqual([row['container'] for row in rows], [str(replacement.pk)])


class StockControlIntegrityTests(OperationFixtures, TestCase):
    def test_expired_lot_with_legacy_missing_use_by_cannot_be_released(self):
        source, _, _ = self.receive(accepted=False, expires_on=timezone.localdate() - timedelta(days=1))
        StockContainer.objects.filter(pk=source.pk).update(use_by=None)
        with self.assertRaises(ValidationError):
            control_container(self.ops, source.pk, expected=source.version, status='AVAILABLE', reason='Test')
        source.refresh_from_db()
        self.assertEqual(source.status, 'PENDING')

    def test_reversing_transfer_checks_original_storage_is_still_active(self):
        origin = save_location(self.ops, {'code': 'OLD', 'name': 'Origine', 'kind': self.storage_kind})
        source, _, _ = self.receive(location=origin)
        movement = transfer_stock(self.ops, source.pk, key=uuid.uuid4(), destination=self.freezer, reason='Test')
        origin = save_location(self.ops, {'active': False}, pk=origin.pk, expected=origin.version)
        key = uuid.uuid4()
        with self.assertRaises(ValidationError):
            reverse_stock(self.ops, movement.pk, key=key, reason='Annulation')
        source.refresh_from_db()
        self.assertEqual((source.location_id, source.quantity), (self.freezer.pk, 10))
        self.assertFalse(StockMovement.objects.filter(key=key).exists())
        save_location(self.ops, {'active': True}, pk=origin.pk, expected=origin.version)
        reverse_stock(self.ops, movement.pk, key=key, reason='Annulation')
        source.refresh_from_db()
        self.assertEqual((source.location_id, source.quantity), (origin.pk, 10))
        self.assertEqual(reconcile_stock(self.ops), [])

    def test_reversal_cannot_restore_stock_into_destroyed_container(self):
        source, _, _ = self.receive()
        movement = remove_stock(self.ops, source.pk, key=uuid.uuid4(),
            amount=10, unit=self.unit, kind='DESTRUCTION', reason='Clôture')
        source.refresh_from_db()
        control_container(self.ops, source.pk, expected=source.version, status='DESTROYED', reason='Clôture')
        with self.assertRaises(ValidationError):
            reverse_stock(self.ops, movement.pk, key=uuid.uuid4(), reason='Annulation')
        source.refresh_from_db()
        self.assertEqual((source.status, source.quantity), ('DESTROYED', 0))
        self.assertEqual(reconcile_stock(self.ops), [])


class ReservationRaceTests(OperationFixtures, TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_competing_reservations_have_no_overbooking_or_partial_movement(self):
        self.__dict__.update(fixtures())
        source, _, _ = self.receive(quantity=10)
        barrier = Barrier(2)

        def reserve():
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                reserve_stock(self.admin, source.pk, key=uuid.uuid4(),
                    amount=7, unit=self.unit, reference='Demande parallèle')
                return 'saved'
            except ValidationError:
                return 'rejected'
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(reserve) for _ in range(2)]
            outcomes = [future.result(timeout=45) for future in futures]
        self.assertCountEqual(outcomes, ['saved', 'rejected'])
        source.refresh_from_db()
        self.assertEqual((source.quantity, source.reserved, source.reservations.get().remaining), (10, 7, 7))
        self.assertEqual(StockMovement.objects.filter(kind='RESERVATION').count(), 1)
        self.assertEqual(reconcile_stock(self.admin), [])
