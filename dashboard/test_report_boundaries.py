"""Only released reports may be handed to recipients; only they confirm receipt."""
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from botocore.exceptions import ClientError, ConnectTimeoutError, UnknownEndpointError
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from core.exceptions import InvalidTransitionError
from core.models import Request
from core.workflow import transition
from notifications.models import Notification
from plagenor.test_documents import valid_pdf_bytes


@override_settings(
    SECURE_SSL_REDIRECT=False,
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    },
)
class ReportReleaseTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=folder.name))
        cache.clear()
        self.addCleanup(cache.clear)
        self.ops = User.objects.create_user('review-ops', role='PLATFORM_ADMIN')
        self.owner = User.objects.create_user('review-owner', role='CLIENT')
        self.member = User.objects.create_user('review-member', role='MEMBER')
        self.req = Request.objects.create(
            channel='GENOCLAB', status='REPORT_UPLOADED', requester=self.owner,
            display_id='REV-01', report_token=uuid4(), assigned_to=self.member.member_profile,
            report_file=default_storage.save('reports/review.pdf', ContentFile(valid_pdf_bytes())),
        )
        self.viewer = reverse('report_view', args=[self.req.report_token])
        self.raw = self.req.report_file.url
        self.confirm = reverse('dashboard:client_confirm', args=[self.req.pk])

    def release(self):
        transition(self.req, 'REPORT_VALIDATED', self.ops)
        sent = 'SENT_TO_CLIENT' if self.req.channel == 'GENOCLAB' else 'SENT_TO_REQUESTER'
        transition(self.req, sent, self.ops)

    def assert_stream(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), valid_pdf_bytes())
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('private', response['Cache-Control'])

    def test_no_external_access_or_feedback_during_review_and_revision(self):
        for status in ('DRAFT', 'REPORT_UPLOADED', 'REPORT_VALIDATED', 'ANALYSIS_STARTED',
                       'REJECTED', 'ARCHIVED', 'SENT_TO_REQUESTER'):
            with self.subTest(status=status):
                self.req.status = status
                self.req.save(update_fields=['status'])
                self.assertEqual(self.client.get(self.viewer).status_code, 404)
                self.assertEqual(self.client.get(self.viewer + 'download/').status_code, 404)
                for path in ('delivered/', 'acknowledge/', 'rate/'):
                    response = self.client.post(self.viewer + path, {'rating': 4})
                    self.assertEqual(response.status_code, 404)
                self.client.force_login(self.owner)
                self.assertEqual(self.client.get(self.raw).status_code, 404)
                self.client.logout()
        self.req.refresh_from_db()
        self.assertFalse(self.req.report_delivered or self.req.citation_acknowledged)
        self.assertIsNone(self.req.service_rating)

    def test_release_history_must_belong_to_latest_review(self):
        self.release()
        transition(self.req, 'COMPLETED', self.owner)
        transition(self.req, 'ARCHIVED', self.ops)
        self.assert_stream(self.viewer + 'download/')
        self.req.history.create(from_status='ANALYSIS_FINISHED', to_status='REPORT_UPLOADED')
        self.assertEqual(self.client.get(self.viewer).status_code, 404)
        self.req.history.create(from_status='REPORT_UPLOADED', to_status='REPORT_VALIDATED', forced=True)
        self.req.history.create(from_status='REPORT_VALIDATED', to_status='SENT_TO_CLIENT')
        self.assertEqual(self.client.get(self.viewer).status_code, 404)

    def test_unrelated_account_cannot_act_for_recipient_or_read_raw_media(self):
        self.release()
        for role in ('CLIENT', 'MEMBER'):
            self.client.force_login(User.objects.create_user('unrelated-' + role, role=role))
            for url in (self.viewer, self.raw, self.viewer + 'download/'):
                self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(self.viewer + 'rate/', {'rating': 2}).status_code, 404)
        self.req.refresh_from_db()
        self.assertIsNone(self.req.service_rating)

    def test_staff_preview_cannot_confirm_delivery_or_acknowledge_for_owner(self):
        for user in (self.ops, self.member):
            self.client.force_login(user)
            self.assert_stream(self.raw)
            self.assert_stream(self.viewer + 'download/')
            for path in ('delivered/', 'acknowledge/', 'rate/'):
                self.assertEqual(self.client.post(self.viewer + path, {'rating': 5}).status_code, 404)
        self.req.refresh_from_db()
        self.assertFalse(self.req.report_delivered or self.req.citation_acknowledged)
        self.assertIsNone(self.req.service_rating)
        self.req.assigned_to = None
        self.req.save(update_fields=['assigned_to'])
        self.assertEqual(self.client.get(self.raw).status_code, 404)
        self.req.informed_members.add(self.member.member_profile)
        self.assert_stream(self.raw)
        self.req.informed_members.clear()
        self.assertEqual(self.client.get(self.raw).status_code, 404)

    def test_consultation_is_separate_from_receipt_and_idempotent(self):
        self.release()
        page = self.client.get(self.viewer)
        self.assertEqual(page.status_code, 200)
        self.assertIn('no-store', page['Cache-Control'])
        self.assertEqual(page['Referrer-Policy'], 'no-referrer')
        self.assert_stream(self.viewer + 'download/')
        self.req.refresh_from_db()
        self.assertFalse(self.req.report_delivered)
        for _ in range(2):
            self.assertEqual(self.client.post(self.viewer + 'delivered/').status_code, 204)
        self.req.refresh_from_db()
        self.assertTrue(self.req.report_delivered)
        self.assertFalse(self.req.receipt_confirmed)
        self.assertEqual(Notification.objects.filter(request=self.req, user=self.ops).count(), 1)

    def test_staff_ibtikar_preview_never_offers_recipient_actions(self):
        self.req.channel = 'IBTIKAR'
        self.req.save(update_fields=['channel'])
        self.client.force_login(self.member)
        page = self.client.get(self.viewer)
        self.assertContains(page, f'href="{self.viewer}download/"')
        self.assertNotContains(page, 'id="acknowledgment-modal"')
        self.assertNotContains(page, self.viewer + 'delivered/')
        self.assert_stream(self.viewer + 'download/')

    def test_storage_failure_does_not_count_as_delivery(self):
        self.release()
        with patch.object(default_storage, 'open', side_effect=FileNotFoundError):
            self.assertEqual(self.client.get(self.viewer + 'download/').status_code, 404)
        with patch.object(default_storage, 'exists', side_effect=OSError):
            self.assertEqual(self.client.post(self.viewer + 'delivered/').status_code, 404)
        self.req.refresh_from_db()
        self.assertFalse(self.req.report_delivered)
        self.assertFalse(Notification.objects.filter(request=self.req).exists())

    def assert_outage(self, response):
        self.assertEqual(response.status_code, 503)
        self.assertGreater(int(response['Retry-After']), 0)
        self.assertIn('private', response['Cache-Control'])
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['Referrer-Policy'], 'no-referrer')
        self.assertNotIn(b'synthetic-storage', response.content)
        self.assertNotIn(str(self.req.report_token).encode(), response.content)

    def test_storage_outage_does_not_change_receipt_feedback_or_delivery(self):
        self.req.channel = 'IBTIKAR'
        self.req.save(update_fields=['channel'])
        self.release()
        self.client.force_login(self.owner)
        timeout = ConnectTimeoutError(endpoint_url='https://synthetic-storage.invalid')
        confirm = reverse('dashboard:requester_confirm', args=[self.req.pk])
        with patch.object(default_storage, 'exists', side_effect=timeout):
            self.assert_outage(self.client.get(self.viewer))
            for url in (self.viewer + 'delivered/', self.viewer + 'rate/',
                        self.viewer + 'acknowledge/', confirm):
                self.assert_outage(self.client.post(url, {'rating': 4}))
        endpoint = UnknownEndpointError(service_name='synthetic-storage', region_name='test')
        with patch.object(default_storage, 'exists', side_effect=endpoint):
            self.assert_outage(self.client.post(confirm))
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'SENT_TO_REQUESTER')
        self.assertFalse(self.req.receipt_confirmed or self.req.report_delivered)
        self.assertFalse(self.req.citation_acknowledged)
        self.assertIsNone(self.req.service_rating)
        self.assertFalse(Notification.objects.filter(request=self.req).exists())

    def test_remote_storage_distinguishes_outage_from_missing_and_denied(self):
        self.release()
        outage = ClientError({'Error': {'Code': 'SlowDown', 'Message': 'synthetic-storage'},
                              'ResponseMetadata': {'HTTPStatusCode': 503}}, 'GetObject')
        missing = ClientError({'Error': {'Code': 'NoSuchKey'},
                               'ResponseMetadata': {'HTTPStatusCode': 404}}, 'GetObject')
        with patch.object(default_storage, 'exists', side_effect=outage) as probe:
            self.assertEqual(self.client.get(self.raw).status_code, 404)
            probe.assert_not_called()
            self.assert_outage(self.client.get(self.viewer))
        self.client.force_login(self.owner)
        for failure in (outage, ConnectTimeoutError(endpoint_url='https://synthetic-storage.invalid')):
            with patch.object(default_storage, 'open', side_effect=failure):
                self.assert_outage(self.client.get(self.viewer + 'download/'))
                self.assert_outage(self.client.get(self.raw))
        with patch.object(default_storage, 'open', side_effect=missing):
            self.assertEqual(self.client.get(self.raw).status_code, 404)
        self.assert_stream(self.viewer + 'download/')

    def test_lazy_fetch_failure_closes_storage_handle(self):
        class UnavailableFile(BytesIO):
            def seekable(self):
                raise ConnectTimeoutError(endpoint_url='https://synthetic-storage.invalid')

        self.release()
        stream = UnavailableFile()
        with patch.object(default_storage, 'open', return_value=stream):
            self.assert_outage(self.client.get(self.viewer + 'download/'))
        self.assertTrue(stream.closed)

    def test_missing_report_is_not_announced_or_counted(self):
        self.release()
        default_storage.delete(self.req.report_file.name)
        self.assertEqual(self.client.get(self.viewer + 'download/').status_code, 404)
        self.assertEqual(self.client.get(self.viewer).status_code, 404)
        self.assertEqual(self.client.post(self.viewer + 'delivered/').status_code, 404)
        self.client.force_login(self.owner)
        self.client.post(self.confirm)
        self.req.refresh_from_db()
        self.assertFalse(self.req.report_delivered or self.req.receipt_confirmed)
        self.assertEqual(self.req.status, 'SENT_TO_CLIENT')
        self.assertFalse(Notification.objects.filter(request=self.req).exists())

    def test_receipt_requires_release_and_rolls_back_with_workflow(self):
        self.client.force_login(self.owner)
        self.client.post(self.confirm)
        self.req.refresh_from_db()
        self.assertFalse(self.req.receipt_confirmed)
        self.release()
        with patch('core.workflow.transition', side_effect=InvalidTransitionError('test')) as change:
            self.client.post(self.confirm)
        change.assert_called_once()
        self.req.refresh_from_db()
        self.assertFalse(self.req.receipt_confirmed)
        self.assertIsNone(self.req.receipt_confirmed_at)
        self.assertEqual(self.req.status, 'SENT_TO_CLIENT')
        self.assertFalse(Notification.objects.filter(request=self.req).exists())

    def test_explicit_owner_confirmation_is_idempotent(self):
        self.release()
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(self.confirm).status_code, 302)
        self.req.refresh_from_db()
        first = self.req.receipt_confirmed_at
        self.assertTrue(self.req.receipt_confirmed)
        self.assertEqual(self.req.status, 'COMPLETED')
        self.assertEqual(self.client.post(self.confirm).status_code, 302)
        self.req.refresh_from_db()
        self.assertEqual(self.req.receipt_confirmed_at, first)
        self.assertEqual(self.req.history.filter(to_status='COMPLETED').count(), 1)
        self.assertEqual(Notification.objects.filter(request=self.req, user=self.ops).count(), 1)

    def test_ibtikar_controls_are_separate_and_keep_citation_gate(self):
        self.req.channel = 'IBTIKAR'
        self.req.save(update_fields=['channel'])
        self.release()
        self.client.force_login(self.owner)
        page = self.client.get(reverse('dashboard:requester'))
        self.assertNotContains(page, 'onclick="window.open(\'{}'.format(self.viewer))
        self.assertContains(page, f'href="{self.viewer}"')
        self.assertContains(page, reverse('dashboard:requester_confirm', args=[self.req.pk]))
        self.assertEqual(self.client.get(self.viewer + 'download/').status_code, 302)
        self.assertEqual(self.client.post(self.viewer + 'acknowledge/').status_code, 200)
        self.assert_stream(self.viewer + 'download/')
        self.assert_stream(self.raw)
        self.req.refresh_from_db()
        self.assertFalse(self.req.receipt_confirmed)

    def test_member_commercial_documents_follow_current_assignment(self):
        order = default_storage.save('orders/order.pdf', ContentFile(valid_pdf_bytes()))
        generated = default_storage.save('documents/example.pdf', ContentFile(valid_pdf_bytes()))
        self.req.order_file = order
        self.req.save(update_fields=['order_file'])
        self.client.force_login(self.member)
        self.assert_stream('/media/' + order)
        self.assertEqual(self.client.get('/media/' + generated).status_code, 404)
        self.req.assigned_to = None
        self.req.save(update_fields=['assigned_to'])
        self.assertEqual(self.client.get('/media/' + order).status_code, 404)

    def test_member_personal_image_is_not_shared_with_other_members(self):
        profile = self.member.member_profile
        profile.gift_image = default_storage.save('gifts/photo.jpg', ContentFile(b'synthetic'))
        profile.save(update_fields=['gift_image'])
        self.client.force_login(self.member)
        response = self.client.get(profile.gift_image.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), b'synthetic')
        self.client.force_login(User.objects.create_user('other-member', role='MEMBER'))
        self.assertEqual(self.client.get(profile.gift_image.url).status_code, 404)
