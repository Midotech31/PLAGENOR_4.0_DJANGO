"""Synthetic custody checks. No biological material, identity or real signature."""
import hashlib
import json
import tempfile
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from core.models import IssuedDocument, Request, Service
from erp.models import AnalysisRun, ConsumptionProfile, RunInput
from plagenor.test_documents import valid_pdf_bytes


@override_settings(SECURE_SSL_REDIRECT=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class TraceAnnexTests(TestCase):
    def setUp(self):
        self.enterContext(override_settings(MEDIA_ROOT=self.enterContext(tempfile.TemporaryDirectory())))
        self.member = User.objects.create_user('trace-agent', role='MEMBER')
        self.client.force_login(self.member)
        self.service = Service.objects.create(code='QA-TR', name='QA')
        self.req = Request.objects.create(
            channel='IBTIKAR', display_id='TRACE-QA', status='ANALYSIS_FINISHED',
            service=self.service, assigned_to=self.member.member_profile,
        )
        self.url = reverse('dashboard:analyst_upload_report', args=[self.req.pk])
        self.data = dict(trace_run='RUN-01', trace_raw_ref='ARCH-02',
                         trace_raw_sha256=hashlib.sha256(b'raw fixture').hexdigest(),
                         trace_interpretation_ref='OBS-v2',
                         trace_interpretation_sha256=hashlib.sha256(b'obs fixture').hexdigest(),
                         trace_method='METHOD-TEST/v02', trace_signature='SIGNATURE-REF-TEST')

    def upload(self, **data):
        pdf = SimpleUploadedFile('test.pdf', valid_pdf_bytes(), 'application/pdf')
        response = self.client.post(self.url, dict(data, report_file=pdf))
        self.req.refresh_from_db()
        return response

    def run_for(self, req):
        profile = ConsumptionProfile.objects.create(code='R-01', service=self.service, protocol_reference='QA')
        return AnalysisRun.objects.create(code='RUN-01', request=req, profile=profile,
            sample_count=1, planned_on=date.today(), created_by=self.member, status='COMPLETED')

    def test_incomplete_or_foreign_trace_cannot_be_silently_discarded(self):
        other = Request.objects.create(display_id='OTHER-TRACE', channel='IBTIKAR')
        self.run_for(other)
        for change in ({}, {'trace_raw_sha256': 'not-a-hash'}, {'trace_method': ' '},
                       {'trace_raw_ref': 'wrong\nref'}, {'trace_raw_ref': ['A', 'B']}):
            with self.subTest(change=change):
                self.upload(**{**self.data, **change})
                self.assertEqual(self.req.status, 'ANALYSIS_FINISHED')
                self.assertFalse(self.req.report_file)
        self.assertFalse(self.req.history.exists())

    def test_revision_needs_a_reason_and_does_not_overwrite_prior_event(self):
        self.run_for(self.req)
        self.req.history.create(to_status='REPORT_UPLOADED', actor=self.member)
        self.upload(**self.data)
        self.assertFalse(self.req.report_file)
        self.upload(**self.data, trace_reason='Correction de référence')
        self.assertEqual(self.req.status, 'REPORT_UPLOADED')
        self.assertEqual(self.req.history.filter(to_status='REPORT_UPLOADED').count(), 2)

    def test_reassignment_during_upload_denies_old_operator(self):
        from unittest.mock import patch
        from core.uploads import validate_upload

        def reassign(file, policy):
            validate_upload(file, policy)
            Request.objects.filter(pk=self.req.pk).update(assigned_to=None)

        with patch('dashboard.views.analyst.validate_upload', side_effect=reassign):
            self.assertEqual(self.upload().status_code, 403)
        self.assertFalse(self.req.report_file)

    def test_media_write_error_and_incomplete_readback_never_seal_bad_bytes(self):
        from unittest.mock import patch
        from django.core.files.storage import FileSystemStorage
        from django.core.files.base import ContentFile

        for failure in (OSError('temporary failure'), None):
            with self.subTest(failure=failure):
                with patch.object(FileSystemStorage, '_save', side_effect=failure) if failure else patch.object(
                        FileSystemStorage, '_open', return_value=ContentFile(b'truncated')):
                    self.assertEqual(self.upload().status_code, 302)
                self.assertEqual(self.req.status, 'ANALYSIS_FINISHED')
                self.assertFalse(self.req.report_file)
                self.assertFalse(self.req.history.exists())

    def test_revised_report_cannot_drop_the_prior_annex(self):
        from core.workflow import transition
        self.run_for(self.req)
        self.upload(**self.data)
        ops = User.objects.create_user('trace-ops-2', role='PLATFORM_ADMIN')
        transition(self.req, 'ANALYSIS_STARTED', ops, notes='Synthetic correction')
        transition(self.req, 'ANALYSIS_FINISHED', self.member)
        first = self.req.report_file.name
        self.upload()
        self.assertEqual(self.req.status, 'ANALYSIS_FINISHED')
        self.assertEqual(self.req.report_file.name, first)
        self.upload(**self.data, trace_reason='Révision documentée')
        self.assertEqual(self.req.status, 'REPORT_UPLOADED')
        self.assertNotEqual(self.req.report_file.name, first)

    def test_chain_binds_inputs_and_report_and_displays_declared_provenance(self):
        run = self.run_for(self.req)
        item = RunInput.objects.create(run=run, source_key='line-1', label='Synthetic')
        self.upload(**self.data)
        self.assertEqual(self.req.status, 'REPORT_UPLOADED')
        self.assertTrue(self.req.report_file.name.startswith('reports/v2-'))
        proof = IssuedDocument.objects.get(kind='report-proof', number=str(self.req.history.get().pk))
        stored = json.loads(bytes(proof.content))
        self.assertEqual(stored['sha256'], hashlib.sha256(valid_pdf_bytes()).hexdigest())
        trace = stored['trace']
        self.assertEqual(trace['run_id'], str(run.pk))
        self.assertEqual(trace['input_ids'], [str(item.pk)])
        self.assertEqual(trace['raw_sha256'], self.data['trace_raw_sha256'])
        self.assertEqual(trace['interpretation_ref'], 'OBS-v2')
        self.assertEqual(trace['signature'], 'SIGNATURE-REF-TEST')
        self.client.force_login(User.objects.create_user('review-trace', role='PLATFORM_ADMIN'))
        page = self.client.get(reverse('dashboard:admin_report_review', args=[self.req.pk]))
        self.assertContains(page, 'OBS-v2')
        self.assertContains(page, 'RUN-01')
