"""Operations on existing runs after their parent requests change state."""
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from erp import test_cdc_native_integration as integration
from erp.models import RunOperation
from erp.services.consumption import reservation_proposal, reserve_run
from erp.services.procurement import create_plan, link_run_shortages
from erp.test_operations import OperationFixtures


@override_settings(SECURE_SSL_REDIRECT=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class RunRequestGuardTests(OperationFixtures, TestCase):
    def setUp(self):
        self.req, self.run = integration.CdcNativeIntegrationTests.analytical_run(self, amount=2)
        self.detail = reverse('erp:run-detail', args=[self.run.pk])
        self.procurement = reverse('erp:run-procurement', args=[self.run.pk])
        self.client.force_login(self.ops)

    def url(self, action):
        return reverse('erp:run-operation', args=[self.run.pk, action])

    def test_rejected_and_archived_requests_keep_history_but_have_no_operation_forms(self):
        for status, archived in [('REJECTED', False), ('ARCHIVED', False), ('ASSIGNED', True)]:
            self.req.status, self.req.archived = status, archived
            self.req.save()
            page = self.client.get(self.detail)
            self.assertContains(page, self.run.code)
            for url in (self.url('reserve'), self.url('confirm'), self.url('cancel'), self.procurement):
                with self.subTest(status=status, url=url):
                    self.assertNotContains(page, url)
                    self.assertEqual(self.client.get(url).status_code, 404)
                    self.assertEqual(self.client.post(url, {'reason': 'Stale'}).status_code, 404)
        self.assertFalse(RunOperation.objects.filter(run=self.run).exists())

    def test_closed_request_keeps_authorised_cancellation_and_releases_stock(self):
        container, _, _ = self.receive(quantity=5)
        reserve_run(self.ops, self.run.pk, expected=self.run.version, key=uuid4(),
                    allocations=reservation_proposal(self.ops, self.run)['allocations'], reason='Test')
        self.run.refresh_from_db()
        self.req.status = 'CLOSED'
        self.req.save()
        page = self.client.get(self.detail)
        for url in (self.url('reserve'), self.url('confirm'), self.procurement):
            self.assertNotContains(page, url)
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertContains(page, self.url('cancel'))
        data = {'expected_version': self.run.version, 'key': uuid4(), 'reason': 'Libération'}
        self.req.informed_members.add(self.second.member_profile)
        self.client.force_login(self.second)
        self.assertNotContains(self.client.get(self.detail), self.url('cancel'))
        self.assertEqual(self.client.post(self.url('cancel'), data).status_code, 403)
        self.client.force_login(self.ops)
        self.assertRedirects(self.client.post(self.url('cancel'), data), self.detail)
        self.run.refresh_from_db()
        container.refresh_from_db()
        self.assertEqual(self.run.status, 'CANCELLED')
        self.assertEqual((container.quantity, container.reserved), (5, 0))

    def test_reservation_rechecks_closure_after_proposal(self):
        container, _, _ = self.receive(quantity=5)
        proposal = reservation_proposal(self.ops, self.run)
        self.req.status = 'CLOSED'
        self.req.save()
        with self.assertRaises(ValidationError):
            reserve_run(self.ops, self.run.pk, expected=self.run.version, key=uuid4(),
                        allocations=proposal['allocations'], reason='Test')
        self.assertFalse(RunOperation.objects.filter(run=self.run).exists())
        container.refresh_from_db()
        self.assertEqual(container.reserved, 0)

    def test_procurement_rechecks_closure_after_plan_selection(self):
        plan = create_plan(self.ops, reference='STALE-RUN', year=timezone.localdate().year,
                           title='Plan test', category=self.article.category, location=self.freezer)
        self.req.status = 'CLOSED'
        self.req.save()
        with self.assertRaises(ValidationError):
            link_run_shortages(self.ops, self.run.pk, plan.pk,
                               expected_run=self.run.version, reason='Test')
