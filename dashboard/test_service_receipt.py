"""One synthetic GENOCLAB dossier through public HTTP views and ERP services.

The documents are fixtures, not evidence of a scientific signature, method
validation or an approved price. No account, network mail or hosted storage.
"""
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Technique, User
from core.models import Invoice, IssuedDocument, Request, Service
from core.report_integrity import current_report_trace
from erp.models import RunAllocation
from erp.services.biobank import source_samples
from erp.services.consumption import (
    confirm_run, create_run, reservation_proposal, reserve_run, save_profile, save_rule,
)
from erp.services.stock import reconcile_stock
from erp.test_operations import OperationFixtures
from notifications.models import Notification
from plagenor.test_documents import valid_pdf_bytes


def attachment(name):
    return SimpleUploadedFile(name, valid_pdf_bytes(), content_type='application/pdf')


@override_settings(
    SECURE_SSL_REDIRECT=False,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    },
)
class CommercialJourneyTests(OperationFixtures, TestCase):
    def session(self, user):
        client = Client()
        client.force_login(user)
        return client

    def step(self, client, route, status, *, target=None, **data):
        url = reverse('dashboard:' + route, args=[target or self.req.pk])
        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(url, data)
        self.assertEqual(response.status_code, 302, route)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, status, route)

    def complete_stock_record(self):
        """Use the actual ERP services on the same submitted sample and request."""
        profile = save_profile(self.ops, {'code': 'SYN-PROFILE', 'name': 'Test',
            'service': self.req.service, 'reference_samples': 1, 'protocol_reference': 'SYN-TEST'})
        save_rule(self.ops, profile.pk, {'article': self.article, 'quantity': Decimal(1),
            'unit': self.unit, 'basis': 'PROPORTIONAL'}, expected=profile.version)
        source = source_samples(self.ops, self.req)[0]
        run = create_run(self.ops, request=self.req, profile=profile, code='SYN-RUN',
            name='Test', sample_count=1, planned_on=timezone.localdate(), source_keys=[source['key']])
        container, _, _ = self.receive(quantity=2)
        reserve_run(self.ops, run.pk, expected=run.version, key=uuid4(),
                    allocations=reservation_proposal(self.ops, run)['allocations'], reason='Test')
        run.refresh_from_db()
        allocation = RunAllocation.objects.get(requirement__run=run)
        confirm_run(self.ops, run.pk, expected=run.version, key=uuid4(),
                    actuals={str(allocation.pk): '1'}, confirmed=True, reason='Test')
        container.refresh_from_db()
        self.assertEqual((container.quantity, container.reserved), (1, 0))
        self.assertEqual(reconcile_stock(self.ops), [])
        return run

    def test_submission_to_archived_receipt_with_document_and_payment_guards(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=folder))
        customer = User.objects.create_user('test-client', role='CLIENT', email='client@example.invalid')
        finance = User.objects.create_user('test-finance', role='FINANCE')
        service = Service.objects.create(code='SYN-COM', name_fr='Prestation fictive',
                                         channel_availability='GENOCLAB', genoclab_price=40)
        member = self.operator.member_profile
        member.techniques.add(Technique.objects.create(name_fr=service.code))
        client, ops, analyst, accountant = map(self.session, (customer, self.ops, self.operator, finance))

        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(reverse('dashboard:client_create'), {
                'service_id': service.pk, 'title': 'Dossier synthétique', 'sample_0_sample_code': 'SYN-01',
            })
        self.assertEqual(response.status_code, 302)
        req = self.req = Request.objects.get(requester=customer, service=service)
        self.assertEqual((req.channel, req.status), ('GENOCLAB', 'REQUEST_CREATED'))
        self.assertTrue(Notification.objects.filter(request=req, user=self.ops).exists())
        self.step(ops, 'admin_prepare_quote', 'QUOTE_SENT', action='send', item_label_0='Test',
                  item_quantity_0='1', item_unit_price_0='40', admin_fees='0', report_fees='0', vat_rate='2.5')
        self.assertEqual(req.quote_amount, Decimal('41.00'))
        self.step(client, 'client_accept_quote', 'QUOTE_VALIDATED_BY_CLIENT')
        self.step(client, 'client_upload_order', 'ORDER_UPLOADED', order_file=attachment('order.pdf'))
        for _ in range(2):
            self.step(ops, 'admin_generate_invoice', 'INVOICE_GENERATED')
        invoice = Invoice.objects.get(request=req)
        self.assertEqual((invoice.client, invoice.total_ttc), (customer, req.quote_amount))
        for kind, number, pk in [('QUOTE', req.quote_number, req.pk),
                                  ('INVOICE', invoice.invoice_number, invoice.pk)]:
            original = IssuedDocument.objects.get(kind=kind, number=number)
            response = client.get(reverse('dashboard:download_' + kind.lower(), args=[pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(sha256(b''.join(response.streaming_content)).hexdigest(), original.sha256)

        self.step(ops, 'admin_assign', 'ASSIGNED', member_id=member.pk)
        self.step(analyst, 'analyst_accept', 'ASSIGNED')
        self.assertTrue(req.assignment_accepted)
        self.step(analyst, 'analyst_suggest_appointment', 'APPOINTMENT_PROPOSED',
                  appointment_date=(timezone.localdate() + timedelta(days=1)).isoformat())
        self.step(client, 'client_confirm_appointment', 'APPOINTMENT_CONFIRMED')
        for status in ['SAMPLE_RECEIVED', 'ANALYSIS_STARTED']:
            self.step(analyst, 'analyst_action', status, to_status=status)
        run = self.complete_stock_record()
        for status in ['ANALYSIS_FINISHED', 'PAYMENT_PENDING']:
            self.step(analyst, 'analyst_action', status, to_status=status)

        payment = {'target': invoice.pk, 'payment_status': 'COMPLETED', 'verification_note': 'Test synthétique'}
        self.step(accountant, 'finance_payment_status', 'PAYMENT_PENDING', **payment)
        self.step(analyst, 'analyst_upload_report', 'PAYMENT_PENDING', report_file=attachment('early.pdf'))
        invoice.refresh_from_db()
        self.assertEqual(invoice.payment_status, 'PENDING')
        self.assertFalse(req.report_file)
        self.step(client, 'client_upload_payment', 'PAYMENT_PROOF_UPLOADED',
                  payment_receipt_file=attachment('payment.pdf'))
        self.step(accountant, 'finance_payment_status', 'PAYMENT_CONFIRMED', **payment)
        invoice.refresh_from_db()
        self.assertEqual((invoice.payment_status, req.payment_verified_by), ('COMPLETED', finance))

        self.step(analyst, 'analyst_upload_report', 'REPORT_UPLOADED',
                  report_file=attachment('report.pdf'), trace_run=run.code,
                  trace_raw_ref='SYN-RAW', trace_raw_sha256=sha256(b'synthetic input').hexdigest(),
                  trace_interpretation_ref='SYN-OBS', trace_interpretation_sha256=sha256(b'test').hexdigest(),
                  trace_method='SYN-TEST')
        download = reverse('report_view', args=[req.report_token]) + 'download/'
        self.assertEqual(client.get(download).status_code, 404)
        self.step(ops, 'admin_report_review', 'REPORT_VALIDATED', action='validate', report_key=req.report_file.name)
        self.step(client, 'client_confirm', 'REPORT_VALIDATED')
        self.assertFalse(req.receipt_confirmed)
        self.step(ops, 'admin_transition', 'SENT_TO_CLIENT', to_status='SENT_TO_CLIENT', report_key=req.report_file.name)
        self.assertEqual(b''.join(client.get(download).streaming_content), valid_pdf_bytes())
        for _ in range(2):
            self.step(client, 'client_confirm', 'COMPLETED')
        self.assertTrue(req.receipt_confirmed)
        self.assertEqual(req.history.filter(to_status='COMPLETED').get().actor, customer)
        self.step(ops, 'admin_transition', 'ARCHIVED', to_status='ARCHIVED')
        trace = current_report_trace(req)
        self.assertEqual(trace['run_id'], str(run.pk))
        self.assertEqual(trace['input_ids'], [str(run.inputs.get().pk)])
        self.assertEqual(trace['consumption_ids'], [str(run.consumptions.get().pk)])
        self.assertFalse(req.history.filter(forced=True).exists())
        self.assertEqual(b''.join(client.get(download).streaming_content), valid_pdf_bytes())

    @override_settings(DOCUMENT_PDF_ENABLED=False)
    def test_ibtikar_form_staff_price_finance_code_and_one_debit_after_receipt(self):
        """Exercise the service's electronic form, not the scientific method itself."""
        from io import BytesIO

        from docx import Document

        from core.models import ServicePricing
        from core.test_ibtikar_forms import document_text, fixture, posted

        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=folder))
        owner = User.objects.create_user('synthetic-owner', role='REQUESTER', email='owner@example.invalid')
        finance = User.objects.create_user('synthetic-finance', role='FINANCE')
        service = Service.objects.create(code='EGTP-SeqS', name_fr='Prestation témoin',
                                         channel_availability='IBTIKAR')
        # Explicit test inputs, never a tariff or an annual allocation.
        ServicePricing.objects.create(service=service, channel='IBTIKAR', pricing_type='OVERRIDE',
                                      name='Test', amount=Decimal('20.75'))
        member = self.operator.member_profile
        member.techniques.add(Technique.objects.create(name_fr=service.code))
        client, ops, analyst, accountant = map(self.session, (owner, self.ops, self.operator, finance))
        start, charge = Decimal('100.80'), Decimal('22.35')
        balance = reverse('dashboard:requester_declare_balance')
        self.assertEqual(client.post(balance, {'declared_balance': str(start)}).status_code, 302)
        _, applicant, params, samples = fixture(service.code)
        applicant.update(declared_balance=str(start), email=owner.email)
        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(reverse('ibtikar:new', args=[service.code]), posted(applicant, params, samples))
        self.assertEqual(response.status_code, 302)
        req = self.req = Request.objects.get(requester=owner, service=service)
        self.assertEqual((req.channel, req.status, req.budget_amount), ('IBTIKAR', 'SUBMITTED', Decimal('20.75')))
        form = req.ibtikar_form
        self.assertEqual(form.samples[0]['sample_code'], req.sample_table[0]['sample_code'])
        staff = reverse('ibtikar:staff', args=[req.pk])
        supplement = {'revision': form.revision, 'staff-validated_price': str(charge),
                      'staff-price_justification': 'Révision chiffrée de test'}
        self.assertEqual(client.post(staff, supplement).status_code, 403)
        self.assertEqual(ops.post(staff, supplement).status_code, 302)
        self.assertEqual(ops.post(staff, supplement).status_code, 400)  # stale revision
        form.refresh_from_db()
        self.assertEqual(Decimal(form.estimate['total']), charge)
        self.assertEqual(form.revisions.get(revision=form.revision).actor, self.ops)
        sheet = client.get(reverse('documents:ibtikar_form', args=[req.pk]))
        self.assertEqual(sheet.status_code, 200)
        text = document_text(Document(BytesIO(b''.join(sheet.streaming_content))))
        self.assertIn(samples[0]['sample_code'], text)
        self.assertIn(applicant['full_name'], text)
        for status in ['VALIDATION_PEDAGOGIQUE', 'VALIDATION_FINANCE']:
            self.step(ops, 'admin_transition', status, to_status=status)
        self.step(accountant, 'finance_validate', 'PLATFORM_NOTE_GENERATED', action='approve')
        self.assertEqual(req.admin_validated_price, charge)
        self.assertEqual(req.history.get(to_status='PLATFORM_NOTE_GENERATED').actor, finance)
        self.step(ops, 'admin_transition', 'IBTIKAR_SUBMISSION_PENDING', to_status='IBTIKAR_SUBMISSION_PENDING')
        self.step(ops, 'admin_assign', 'IBTIKAR_SUBMISSION_PENDING', member_id=member.pk)
        self.assertIsNone(req.assigned_to_id)
        for code in ['REF-TEST', 'REF-STALE']:
            self.step(client, 'requester_ibtikar_code', 'IBTIKAR_CODE_SUBMITTED', ibtikar_code=code)
        self.assertEqual(req.ibtikar_external_code, 'REF-TEST')

        self.step(ops, 'admin_assign', 'ASSIGNED', member_id=member.pk)
        self.step(analyst, 'analyst_accept', 'ASSIGNED')
        self.step(analyst, 'analyst_suggest_appointment', 'APPOINTMENT_PROPOSED',
                  appointment_date=timezone.localdate().isoformat())
        self.step(client, 'requester_confirm_appointment', 'APPOINTMENT_CONFIRMED')
        for status in ['SAMPLE_RECEIVED', 'ANALYSIS_STARTED']:
            self.step(analyst, 'analyst_action', status, to_status=status)
        run = self.complete_stock_record()
        self.step(analyst, 'analyst_action', 'ANALYSIS_FINISHED', to_status='ANALYSIS_FINISHED')
        self.step(analyst, 'analyst_upload_report', 'REPORT_UPLOADED',
                  report_file=attachment('receipt.pdf'), trace_run=run.code,
                  trace_raw_ref='INPUT-SYN', trace_raw_sha256=sha256(b'input').hexdigest(),
                  trace_interpretation_ref='OBS-SYN', trace_interpretation_sha256=sha256(b'obs').hexdigest(),
                  trace_method='SYN-TEST')
        self.step(ops, 'admin_report_review', 'REPORT_VALIDATED', action='validate', report_key=req.report_file.name)
        self.step(ops, 'admin_transition', 'SENT_TO_REQUESTER', to_status='SENT_TO_REQUESTER',
                  report_key=req.report_file.name)

        viewer = reverse('report_view', args=[req.report_token])
        self.assertEqual(client.get(viewer + 'download/').status_code, 302)
        self.assertEqual(client.post(viewer + 'acknowledge/').status_code, 200)
        self.assertEqual(b''.join(client.get(viewer + 'download/').streaming_content), valid_pdf_bytes())
        owner.refresh_from_db()
        self.assertEqual(owner.ibtikar_declared_balance, start)
        self.assertFalse(req.history.filter(ibtikar_expected__isnull=False).exists())
        for _ in range(2):
            self.step(client, 'requester_confirm', 'COMPLETED')
        owner.refresh_from_db()
        self.assertEqual(owner.ibtikar_declared_balance, start - charge)
        event = req.history.get(ibtikar_expected__isnull=False)
        self.assertEqual((event.to_status, event.actor, event.ibtikar_expected, event.ibtikar_applied),
                         ('COMPLETED', owner, charge, charge))
        self.step(ops, 'admin_transition', 'CLOSED', to_status='CLOSED')
        self.assertTrue(req.budget_deducted and req.receipt_confirmed)
        self.assertFalse(Invoice.objects.filter(request=req).exists())
        self.assertFalse(req.history.filter(forced=True).exists())
        self.assertEqual(current_report_trace(req)['run_id'], str(run.pk))
