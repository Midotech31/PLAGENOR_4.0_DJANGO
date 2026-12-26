"""IBTIKAR platform notes must reflect the stored amounts, not today's catalog."""

import tempfile
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from docx import Document

from core.ibtikar.models import IbtikarSubmission
from core.ibtikar.schema import schema_digest, schema_for_service
from core.models import Request, Service
from documents.generators import generate_platform_note
from documents.views import _cached_doc_path


class PlatformNoteAmountsTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=folder.name)
        media.enable()
        self.addCleanup(media.disable)
        service = Service.objects.create(code='NOTE-MONEY', name='Service de test')
        self.req = Request.objects.create(
            display_id='NOTE-MONEY-01', title='Recette', channel='IBTIKAR',
            service=service, budget_amount=Decimal('100.15'),
            declared_ibtikar_balance=Decimal('250.90'),
        )

    def note(self):
        # A later change to the catalogue cannot change an existing request.
        with patch('core.pricing.resolve_cost', return_value={
            'total': 999, 'breakdown': {'base_price': 20.75, 'multiplier': 1},
        }):
            note = Document(generate_platform_note(self.req))
        return [p.text for p in note.paragraphs]

    def test_note_preserves_adjusted_amount_and_balance_to_the_centime(self):
        self.req.admin_validated_price = Decimal('80.05')
        lines = self.note()
        self.assertIn('Montant de cette prestation : 80.05 DA', lines)
        self.assertIn('Total : 80.05 DA', lines)
        self.assertIn('Solde IBTIKAR déclaré : 250.90 DA', lines)
        self.assertIn('Prix de base unitaire : 20.75 DA', lines)

    def test_explicit_zero_is_not_an_absent_price(self):
        self.req.admin_validated_price = Decimal('0.00')
        lines = self.note()
        self.assertIn('Montant de cette prestation : 0 DA', lines)
        self.assertIn('Total : 0 DA', lines)

    def test_recorded_budget_is_not_repriced_when_the_catalogue_changes(self):
        lines = self.note()
        self.assertIn('Montant de cette prestation : 100.15 DA', lines)
        self.assertIn('Total : 100.15 DA', lines)
        self.assertNotIn('Total : 999 DA', lines)
        self.req.admin_validated_price = self.req.budget_amount
        validated = self.note()
        self.assertIn('Total : 100.15 DA', validated)
        self.assertNotIn('Source du tarif : Réajusté par administration', validated)

    def test_pending_tariff_is_not_a_zero_cost_or_a_live_estimate(self):
        schema = schema_for_service(self.req.service)
        IbtikarSubmission.objects.create(
            request=self.req, schema=schema, schema_hash=schema_digest(schema),
            estimate={'total': None},
        )
        lines = self.note()
        self.assertIn('Montant de cette prestation : À valider', lines)
        self.assertIn('Total : À valider', lines)

    def test_annual_entitlement_is_not_inferred_from_a_declaration_limit(self):
        lines = self.note()
        annual = next(line for line in lines if line.startswith('Budget annuel par étudiant'))
        self.assertNotIn('200 000 DA', annual)
        self.assertIn('confirmer', annual)

    def test_price_adjustment_invalidates_both_caches_without_erasing_old_files(self):
        for suffix in ('.docx', '.pdf'):
            with self.subTest(suffix=suffix):
                self.req.admin_validated_price = None
                old = _cached_doc_path(self.req, 'PLATFORM_NOTE', suffix)
                old.write_bytes(b'previous generation')
                self.req.admin_validated_price = Decimal('0.00')
                new = _cached_doc_path(self.req, 'PLATFORM_NOTE', suffix)
                self.assertNotEqual(old, new)
                self.assertEqual(old.read_bytes(), b'previous generation')
