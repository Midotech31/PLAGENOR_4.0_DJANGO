"""The authorization register is a private, paginated export of decisions."""
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from accounts.models import User
from erp.authorization_pdf import _snapshot
from erp.models import (
    AuditEvent, AuthorizationEvidence, EquipmentAuthorization,
    Location, LocationType, PlanningResource,
)
from erp.services.authorizations import decide_authorization
from erp.test_safety import pdf_bytes


@override_settings(SECURE_SSL_REDIRECT=False, DOCUMENT_PDF_ENABLED=True, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class RegisterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ops = User.objects.create_user('ops-reg', role='PLATFORM_ADMIN')
        cls.admin = User.objects.create_user('admin-reg', role='SUPER_ADMIN')
        cls.member = User.objects.create_user('operator-reg', role='MEMBER',
                                              first_name='Lina', last_name='Exemple')
        cls.item = PlanningResource.objects.create(
            code='QA-0001', kind='EQUIPMENT', name='Équipement de démonstration', serial_number='DEMO-007',
            location=Location.objects.create(
                code='QA-ROOM', name='Salle fictive',
                kind=LocationType.objects.create(name='Laboratoire', code='LAB')))
        cls.url = reverse('erp:authorization-register')

    def _pdf(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn('private', response['Cache-Control'])
        self.assertIn('no-store', response['Cache-Control'])
        self.assertTrue(response['Content-Disposition'].startswith('attachment; filename="PLAGENOR-habilitations-'))
        reader = PdfReader(BytesIO(response.content))
        self.assertFalse(reader.attachments)
        self.assertAlmostEqual(float(reader.pages[0].mediabox.width), 595, delta=2)
        return [' '.join(page.extract_text().split()) for page in reader.pages]

    def test_roles_and_methods(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        for account in (self.member, User.objects.create_user('fin-reg', role='FINANCE'),
                        User.objects.create_user('client-reg', role='CLIENT'),
                        User.objects.create_user('req-reg', role='REQUESTER')):
            self.client.force_login(account)
            self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.ops)
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_empty_register(self):
        self.client.force_login(self.admin)
        pages = self._pdf()
        self.assertEqual(len(pages), 1)
        self.assertIn('Aucune décision', pages[0])
        self.assertIn('admin-reg', pages[0])

    def test_decisions_and_evidence_by_version(self):
        target = dict(resource_id=self.item.pk, operator_id=self.member.pk)
        first = decide_authorization(self.ops, **target, expected=0, grant=True, reason='QA-INITIAL')
        data = pdf_bytes('PRIVATE-BODY')
        digest = sha256(data).hexdigest()
        AuthorizationEvidence.objects.create(
            authorization=first, uploaded_by=self.ops, decision_version=1, title='ATTEST-123',
            size=len(data), sha256=digest, content=data)
        decide_authorization(self.admin, **target, expected=1, grant=False, reason='QA-RETRAIT')
        decide_authorization(self.ops, **target, expected=2, grant=True, reason='QA-REPRISE',
                             valid_until=timezone.localdate() + timedelta(days=30))
        self.client.force_login(self.ops)
        with self.assertNumQueries(3):
            rows, history, proofs, expected = _snapshot(timezone.localdate())
        self.assertEqual(expected, 3)
        self.assertEqual(rows[0][-1], 'Échéance proche')
        self.assertIn('v3', rows[0][0])
        self.assertIn('v1', proofs[0][0])
        self.assertIn('admin-reg', history[1][2])
        text = ' '.join(self._pdf())
        for word in ('Registre', 'Lina Exemple', 'QA-0001', 'DEMO-007', 'Salle fictive',
                     'QA-INITIAL', 'QA-RETRAIT', 'QA-REPRISE', 'ATTEST-123', 'admin-reg',
                     'Octroi', 'Retrait', 'Africa/Algiers', digest[:16], digest[-16:]):
            self.assertIn(word, text)
        self.assertNotIn('incomplet', text)
        self.assertNotIn('PRIVATE-BODY', text)
        self.assertEqual(AuditEvent.objects.filter(entity_id=first.pk).count(), 3)

    def test_statuses_and_incomplete_history_are_preserved_across_pages(self):
        self.client.force_login(self.admin)
        today, day = timezone.localdate(), timedelta(days=1)
        for i in range(21):
            item = PlanningResource.objects.create(
                kind='EQUIPMENT', code=f'DEV-{i:02}', active=i != 3,
                name='Printer' if i == 4 else 'Appareil avec une désignation précise pour la recette',
            )
            EquipmentAuthorization.objects.create(
                operator=self.member, resource=item, active=i != 0,
                granted_on=today + day if i == 1 else today - day,
                valid_until={2: today - day, 5: today, 6: today + 31 * day}.get(i))
        rows, history, proofs, expected = _snapshot(today)
        self.assertEqual([row[-1] for row in rows[:7]], [
            'Retirée', 'À venir', 'Expirée', 'Inutilisable', 'Hors périmètre', 'Échéance proche', 'En vigueur'])
        self.assertEqual((history, proofs, expected), ([], [], 21))
        pages = self._pdf()
        self.assertGreater(len(pages), 1)
        for index, body in enumerate(pages, start=1):
            self.assertIn(f'Page {index} / {len(pages)}', body)
            if 'DEV-' in body:
                self.assertIn('État actuel', body)
        text = ' '.join(pages)
        self.assertIn('Historique incomplet', text)
        self.assertIn('Aucune pièce jointe', text)
        for i in range(21):
            self.assertEqual(text.count(f'DEV-{i:02}'), 1)

    def test_unlinked_future_events_and_files_do_not_leak_into_snapshot(self):
        future = EquipmentAuthorization.objects.create(operator=self.ops, resource=self.item)
        AuditEvent.objects.create(actor=self.ops, entity_type=EquipmentAuthorization._meta.label_lower,
                                  entity_id=future.pk, action='equipment_granted', after={'version': 2})
        AuthorizationEvidence.objects.create(
            authorization=future, decision_version=2, uploaded_by=self.ops, title='NOT-YET',
            size=1, content=b'X', sha256=sha256(b'X').hexdigest())
        rows, history, proofs, _ = _snapshot(timezone.localdate())
        self.assertEqual(rows[0][-1], 'Inutilisable')
        self.assertEqual((history, proofs), ([], []))

    @override_settings(DOCUMENT_PDF_ENABLED=False)
    def test_no_docx_fallback_or_broken_attachment(self):
        self.client.force_login(self.ops)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('Content-Disposition', response)

        def invalid_pdf(source):
            result = source.with_suffix('.pdf')
            result.write_bytes(b'not a PDF')
            return result

        with patch('erp.authorization_pdf.convert_docx_to_pdf', side_effect=invalid_pdf):
            self.assertEqual(self.client.get(self.url).status_code, 503)
