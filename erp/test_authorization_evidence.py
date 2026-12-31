"""Evidence remains private and bound to the original operator, device and decision."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from pypdf import PdfWriter

from accounts.models import User
from erp.evidence_views import EvidenceForm
from erp.models import AuditEvent, AuthorizationEvidence, PlanningResource
from erp.models.evidence import MAX_EVIDENCE_BYTES
from erp.services.authorizations import decide_authorization


@override_settings(SECURE_SSL_REDIRECT=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class AuthorizationEvidenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ops = User.objects.create_user('qa-evidence', role='PLATFORM_ADMIN')
        cls.admin = User.objects.create_user('qa-director', role='SUPER_ADMIN')
        cls.person = User.objects.create_user('qa-operator', role='MEMBER', first_name='Sam')
        cls.device = PlanningResource.objects.create(code='QA-220', name='QA machine', kind='EQUIPMENT')
        cls.key = {'resource_id': cls.device.pk, 'operator_id': cls.person.pk}
        cls.auth = decide_authorization(cls.ops, **cls.key, grant=True, expected=0, reason='QA-1')
        cls.url = reverse('erp:equipment-evidence', args=[cls.auth.pk])
        cls.decision = reverse('erp:equipment-decision', kwargs=cls.key)
        with PdfWriter() as writer, BytesIO() as output:
            writer.add_blank_page(width=200, height=250)
            writer.write(output)
            cls.pdf = output.getvalue()

    def setUp(self):
        self.client.force_login(self.ops)

    def submit(self, *, data=None, filename='test.PDF', version=1, **fields):
        upload = SimpleUploadedFile(filename, self.pdf if data is None else data, 'application/pdf')
        payload = {'title': 'Attestation QA', 'expected': version, 'file': upload}
        return self.client.post(self.url, {**payload, **fields})

    def test_private_document_with_audit_and_original_bytes(self):
        self.assertContains(self.client.get(self.decision), self.url)
        page = self.client.get(self.url)
        self.assertContains(page, 'multipart/form-data')
        self.assertContains(page, 'QA-220')
        self.assertContains(page, 'Sam')
        self.assertIn('no-store', page.headers['Cache-Control'])
        self.assertRedirects(self.submit(), self.url)
        doc = self.auth.evidence.get()
        self.assertEqual((doc.uploaded_by, doc.decision_version, doc.title), (self.ops, 1, 'Attestation QA'))
        self.assertEqual((doc.size, doc.sha256), (len(self.pdf), sha256(self.pdf).hexdigest()))
        event = AuditEvent.objects.get(entity_id=doc.pk)
        self.assertEqual(event.action, 'authorization_evidence_added')
        self.assertEqual(event.actor_id, self.ops.pk)
        self.assertEqual(event.after, {'authorization': str(self.auth.pk), 'decision_version': 1,
                                       'sha256': doc.sha256, 'size': doc.size})
        self.client.force_login(self.admin)
        download_url = reverse('erp:equipment-evidence-download', args=[doc.pk])
        listing = self.client.get(self.url)
        self.assertContains(listing, download_url)
        self.assertContains(listing, doc.sha256)
        self.assertIn('content', listing.context['documents'][0].get_deferred_fields())
        response = self.client.get(download_url)
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertNotIn('test.PDF', response['Content-Disposition'])
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('private', response['Cache-Control'])
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(b''.join(response.streaming_content), self.pdf)
        with self.assertRaises(ValidationError):
            doc.save()
        with self.assertRaises(ProtectedError):
            self.auth.delete()

    def test_rejects_invalid_incomplete_or_duplicate_files(self):
        for invalid in [
            {'data': b''}, {'data': b'%PDF-1.7\nnot a complete document'},
            {'filename': 'invalid.txt'}, {'expected': ''}, {'title': ' '},
            {'data': b'0' * (MAX_EVIDENCE_BYTES + 1)},
        ]:
            self.assertEqual(self.submit(**invalid).status_code, 400)
        upload = SimpleUploadedFile('truncated.pdf', self.pdf)
        upload.size += 1
        self.assertIn('file', EvidenceForm({'expected': 1, 'title': 'Test'}, {'file': upload}).errors)
        self.assertEqual(self.client.post(self.url).status_code, 400)
        self.assertFalse(self.auth.evidence.exists())
        self.assertRedirects(self.submit(), self.url)
        self.assertEqual(self.submit(filename='same.pdf').status_code, 400)
        self.assertEqual(self.auth.evidence.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action='authorization_evidence_added').count(), 1)
        self.auth.refresh_from_db()
        self.assertEqual(self.auth.version, 1)

    def test_version_conflict_and_history_across_renewal(self):
        self.assertRedirects(self.submit(), self.url)
        decide_authorization(self.ops, **self.key, grant=False, expected=1, reason='QA-2')
        self.assertEqual(self.submit(version=1).status_code, 400)
        self.assertEqual(self.submit(version=2).status_code, 302)
        self.auth.refresh_from_db()
        self.assertFalse(self.auth.active)
        decide_authorization(self.admin, **self.key, grant=True, expected=2, reason='QA-3')
        self.assertEqual(self.submit(version=3).status_code, 302)
        self.assertEqual(list(self.auth.evidence.values_list('decision_version', flat=True)), [3, 2, 1])
        page = self.client.get(self.url)
        for pk in self.auth.evidence.values_list('pk', flat=True):
            self.assertContains(page, reverse('erp:equipment-evidence-download', args=[pk]))

    def test_ordinary_exports_and_audit_do_not_serve_the_document(self):
        self.assertRedirects(self.submit(), self.url)
        evidence = self.auth.evidence.get()
        private_url = reverse('erp:equipment-evidence-download', args=[evidence.pk])
        audit = self.client.get(reverse('erp:audit'))
        self.assertContains(audit, 'authorization_evidence_added')
        for response in (audit, self.client.get(reverse('export_my_data'))):
            for private in (evidence.title, private_url, 'test.PDF', '%PDF-', b64encode(self.pdf).decode()):
                self.assertNotContains(response, private)
        self.client.force_login(self.person)
        exported = self.client.get(reverse('export_my_data'))
        self.assertEqual(set(exported.json()), {'account', 'requests'})
        self.assertNotContains(exported, private_url)
        self.assertNotContains(exported, evidence.title)

    def test_fail_closed_on_missing_record_or_corrupt_content(self):
        self.assertEqual(self.client.get(reverse('erp:equipment-evidence', args=[uuid4()])).status_code, 404)
        self.assertEqual(self.client.get(reverse('erp:equipment-evidence-download', args=[uuid4()])).status_code, 404)
        doc = AuthorizationEvidence.objects.create(
            authorization=self.auth, decision_version=1, title='QA-4',
            uploaded_by=self.ops, content=self.pdf, size=len(self.pdf), sha256='0' * 64)
        self.assertEqual(self.client.get(reverse('erp:equipment-evidence-download', args=[doc.pk])).status_code, 404)

    def test_only_managers_csrf_and_atomicity(self):
        with patch('erp.evidence_views.audit', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.submit()
        self.assertFalse(AuthorizationEvidence.objects.exists())
        self.assertRedirects(self.submit(), self.url)
        download_url = reverse('erp:equipment-evidence-download', args=[self.auth.evidence.get().pk])
        self.assertEqual(self.client.post(download_url).status_code, 405)
        self.assertEqual(self.client.delete(self.url).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.ops)
        self.assertEqual(strict.post(self.url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.get(download_url).status_code, 302)
        for role in ('MEMBER', 'FINANCE', 'CLIENT', 'REQUESTER'):
            user = self.person if role == 'MEMBER' else User.objects.create_user('qa-' + role, role=role)
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.submit().status_code, 403)
            self.assertEqual(self.client.get(download_url).status_code, 403)
        self.assertEqual(self.auth.evidence.count(), 1)
