"""Report bytes and review screens must stay tied to one request revision."""
import hashlib
import json
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from core.exceptions import InvalidTransitionError
from core.models import IssuedDocument, Request
from core.workflow import transition
from plagenor.test_documents import valid_pdf_bytes


@override_settings(
    SECURE_SSL_REDIRECT=False,
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    },
)
class ReportIntegrityTests(TestCase):
    def setUp(self):
        path = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=path))
        cache.clear()
        self.addCleanup(cache.clear)
        self.ops = User.objects.create_user('integrity-admin', role='PLATFORM_ADMIN')
        self.owner = User.objects.create_user('integrity-owner', role='CLIENT')
        self.analyst = User.objects.create_user('integrity-author', role='MEMBER')
        self.req = Request.objects.create(
            display_id='INTEGRITY-01', requester=self.owner, channel='IBTIKAR',
            assigned_to=self.analyst.member_profile, status='ANALYSIS_FINISHED',
            report_token=uuid4(), report_file=self.file('v2-first.pdf'),
        )
        self.viewer = reverse('report_view', args=[self.req.report_token])
        self.review = reverse('dashboard:admin_report_review', args=[self.req.pk])
        self.action = reverse('dashboard:admin_transition', args=[self.req.pk])
        self.confirm = reverse('dashboard:requester_confirm', args=[self.req.pk])

    def file(self, name):
        return default_storage.save('reports/' + name, ContentFile(valid_pdf_bytes()))

    def upload(self):
        transition(self.req, 'REPORT_UPLOADED', self.analyst)

    def change_bytes(self):
        with open(self.req.report_file.path, 'ab') as stream:
            stream.write(b'changed')

    def test_changed_bytes_block_review_without_creating_history(self):
        self.upload()
        self.change_bytes()
        with self.assertRaises(InvalidTransitionError):
            transition(self.req, 'REPORT_VALIDATED', self.ops)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'REPORT_UPLOADED')
        self.assertEqual(self.req.history.count(), 1)

    def test_substituting_a_copy_after_review_blocks_dispatch(self):
        self.upload()
        transition(self.req, 'REPORT_VALIDATED', self.ops)
        self.req.report_file = self.file('different.pdf')
        self.req.save(update_fields=['report_file'])
        with self.assertRaises(InvalidTransitionError):
            transition(self.req, 'SENT_TO_REQUESTER', self.ops)
        self.assertFalse(self.req.history.filter(to_status='SENT_TO_REQUESTER').exists())

    def test_substitution_after_release_blocks_viewer_feedback_and_receipt(self):
        self.upload()
        transition(self.req, 'REPORT_VALIDATED', self.ops)
        transition(self.req, 'SENT_TO_REQUESTER', self.ops)
        self.assertEqual(self.client.post(self.viewer + 'acknowledge/').status_code, 200)
        self.change_bytes()
        self.assertEqual(self.client.get(self.viewer).status_code, 404)
        self.assertEqual(self.client.get(self.viewer + 'download/').status_code, 404)
        self.assertEqual(self.client.post(self.viewer + 'delivered/').status_code, 404)
        self.assertEqual(self.client.post(self.viewer + 'rate/', {'rating': 4}).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.req.report_file.url).status_code, 404)
        self.client.post(self.confirm)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'SENT_TO_REQUESTER')
        self.assertFalse(self.req.receipt_confirmed or self.req.report_delivered)
        self.assertIsNone(self.req.service_rating)

    def test_stale_tab_cannot_validate_return_or_dispatch_a_later_upload(self):
        self.upload()
        self.client.force_login(self.ops)
        key = self.req.report_file.name
        for endpoint, values in [
            (self.review, {'action': 'validate'}),
            (self.review, {'action': 'send_back', 'revision_notes': 'Old feedback'}),
            (self.action, {'to_status': 'REPORT_VALIDATED'}),
            (self.action, {'to_status': 'ANALYSIS_STARTED'}),
        ]:
            self.client.post(endpoint, {**values, 'report_key': 'reports/v2-other.pdf'})
            self.req.refresh_from_db()
            self.assertEqual(self.req.status, 'REPORT_UPLOADED')
        self.assertFalse(self.req.admin_revision_notes)
        self.client.post(self.review, {'action': 'validate', 'report_key': key})
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'REPORT_VALIDATED')
        self.client.post(self.action, {'to_status': 'SENT_TO_REQUESTER'})
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'REPORT_VALIDATED')
        self.client.post(self.action, {'to_status': 'SENT_TO_REQUESTER', 'report_key': key})
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'SENT_TO_REQUESTER')

    def test_evidence_is_private_per_revision_and_atomic(self):
        from django.db import transaction
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.upload()
            raise RuntimeError('synthetic rollback')
        self.req.refresh_from_db()
        self.assertFalse(self.req.history.exists())
        self.assertFalse(IssuedDocument.objects.filter(kind='report-proof').exists())
        self.upload()
        self.client.force_login(self.ops)
        self.client.post(self.review, {
            'action': 'send_back', 'report_key': self.req.report_file.name,
            'revision_notes': 'Synthetic return',
        })
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'ANALYSIS_STARTED')
        old = self.req.report_file.name
        transition(self.req, 'ANALYSIS_FINISHED', self.analyst)
        self.req.report_file = self.file('v2-second.pdf')
        self.req.save(update_fields=['report_file'])
        self.upload()
        transition(self.req, 'REPORT_VALIDATED', self.ops)
        transition(self.req, 'SENT_TO_REQUESTER', self.ops)
        records = list(IssuedDocument.objects.filter(kind='report-proof').order_by('pk'))
        self.assertEqual(len(records), 4)
        first, replacement, reviewed, sent = [json.loads(bytes(row.content)) for row in records]
        self.assertEqual(first['key'], old)
        self.assertEqual(replacement['key'], self.req.report_file.name)
        self.assertEqual(replacement['actor'], self.analyst.pk)
        self.assertEqual(reviewed['actor'], self.ops.pk)
        self.assertEqual(sent['previous'], records[2].sha256)
        self.assertEqual(reviewed['previous'], records[1].sha256)
        self.assertTrue(default_storage.exists(old))
        self.client.logout()
        self.assertEqual(self.client.post(self.viewer + 'acknowledge/').status_code, 200)
        response = self.client.get(self.viewer + 'download/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), valid_pdf_bytes())
        # A changed owner must never inherit a previous customer's report.
        self.req.requester = User.objects.create_user('integrity-other', role='CLIENT')
        self.req.save(update_fields=['requester'])
        self.client.force_login(self.req.requester)
        self.assertEqual(self.client.get(self.viewer).status_code, 404)

    def test_missing_and_damaged_proof_are_never_treated_as_legacy(self):
        self.upload()
        self.client.force_login(self.ops)
        rows = IssuedDocument.objects.filter(kind='report-proof')
        for data in (b'bad', b'{}'):
            rows.update(content=data, sha256=hashlib.sha256(data).hexdigest())
            page = self.client.get(self.review)
            self.assertEqual(page.context['report_trace'], {})
            self.assertEqual(self.client.get(self.req.report_file.url).status_code, 404)
            with self.assertRaises(InvalidTransitionError):
                transition(self.req, 'REPORT_VALIDATED', self.ops)
        rows.all().delete()
        with self.assertRaises(InvalidTransitionError):
            transition(self.req, 'REPORT_VALIDATED', self.ops)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'REPORT_UPLOADED')

    def test_grandfathered_release_retains_private_stream_and_retries_remote_errors(self):
        from io import BytesIO
        from unittest.mock import patch
        from botocore.exceptions import ConnectTimeoutError

        class FailedStream(BytesIO):
            def seekable(self):
                raise ConnectTimeoutError(endpoint_url='https://test.invalid')

        self.req.report_file = self.file('historic.pdf')
        self.req.status = 'SENT_TO_REQUESTER'
        self.req.citation_acknowledged = True
        self.req.save()
        self.req.history.create(from_status='REPORT_UPLOADED', to_status='REPORT_VALIDATED')
        self.req.history.create(from_status='REPORT_VALIDATED', to_status='SENT_TO_REQUESTER')
        failed = FailedStream()
        url = self.viewer + 'download/'
        with patch.object(default_storage, 'open', return_value=failed):
            self.assertEqual(self.client.get(url).status_code, 503)
        self.assertTrue(failed.closed)
        with patch.object(default_storage, 'open', side_effect=FileNotFoundError):
            self.assertEqual(self.client.get(url).status_code, 404)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), valid_pdf_bytes())
        self.assertIn('no-store', response['Cache-Control'])
        self.assertFalse(IssuedDocument.objects.filter(kind='report-proof').exists())

    def test_quick_actions_do_not_bypass_review_or_allow_blank_v2_revision(self):
        self.upload()
        self.client.force_login(self.ops)
        key = self.req.report_file.name
        for target in ('REPORT_VALIDATED', 'ANALYSIS_STARTED'):
            response = self.client.post(self.action, {'to_status': target, 'report_key': key})
            self.assertRedirects(response, self.review, fetch_redirect_response=False)
        self.client.post(self.review, {'action': 'send_back', 'report_key': key, 'revision_notes': '  '})
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'REPORT_UPLOADED')
        self.assertFalse(self.req.admin_revision_notes)
        self.assertEqual(self.req.history.count(), 1)
        self.assertContains(self.client.get(self.review), 'name="revision_notes" required')
        Request.objects.bulk_create([
            Request(display_id=f'NEW-{i}', status='SUBMITTED', channel='IBTIKAR')
            for i in range(51)])
        dashboard = self.client.get(reverse('dashboard:admin_ops'))
        self.assertContains(dashboard, self.review, count=2)
        detail = self.client.get(reverse('dashboard:admin_request_detail', args=[self.req.pk]))
        self.assertContains(detail, self.review)
        for page in (dashboard, detail):
            self.assertNotContains(page, 'name="to_status" value="REPORT_VALIDATED"')

    def test_forced_report_corrections_are_audited_but_never_notify_recipients(self):
        from django.core import mail
        from core.workflow import force_transition
        from notifications.models import Notification

        self.owner.email = 'synthetic@example.test'
        self.owner.save(update_fields=['email'])
        admin = User.objects.create_user('integrity-correction', role='SUPER_ADMIN')
        # Existing dossiers may have no upload proof: forcing their state is
        # not a review and must never enable a subsequent normal dispatch.
        self.req.report_file = self.file('old.pdf')
        self.req.save(update_fields=['report_file'])
        with self.captureOnCommitCallbacks(execute=True):
            force_transition(self.req, 'REPORT_VALIDATED', admin, notes='Synthetic correction')
            with self.assertRaises(InvalidTransitionError):
                transition(self.req, 'SENT_TO_REQUESTER', self.ops)
            force_transition(self.req, 'SENT_TO_REQUESTER', admin, notes='Synthetic correction')
        self.assertEqual(self.req.history.filter(forced=True).count(), 2)
        self.assertFalse(Notification.objects.filter(request=self.req).exists())
        self.assertFalse(mail.outbox)
        self.assertEqual(self.client.get(self.viewer).status_code, 404)

    def test_deleted_actor_retains_original_attribution_but_mismatch_is_refused(self):
        self.upload()
        transition(self.req, 'REPORT_VALIDATED', self.ops)
        transition(self.req, 'SENT_TO_REQUESTER', self.ops)
        prior_id = self.ops.pk
        self.ops.delete()
        event = self.req.history.get(to_status='REPORT_VALIDATED')
        self.assertIsNone(event.actor_id)
        self.assertEqual(self.client.get(self.viewer).status_code, 200)
        row = IssuedDocument.objects.get(kind='report-proof', number=str(event.pk))
        self.assertEqual(json.loads(bytes(row.content))['actor'], prior_id)
        event.actor = self.analyst
        event.save(update_fields=['actor'])
        self.assertEqual(self.client.get(self.viewer).status_code, 404)
