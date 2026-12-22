"""Administrative integrity on IBTIKAR edits, including stale request instances."""
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from core.ibtikar.models import IbtikarSubmission
from core.ibtikar.schema import schema_digest, schema_for_service
from core.ibtikar.services import record_code, save_staff, save_submission
from core.models import Request, Service
from core.test_ibtikar_forms import STATIC, posted


@override_settings(STORAGES=STATIC, SECURE_SSL_REDIRECT=False)
class AdministrativeIntegrityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('applicant', role='REQUESTER')
        cls.ops = User.objects.create_user('first-admin', role='PLATFORM_ADMIN')
        cls.other = User.objects.create_user('second-admin', role='SUPER_ADMIN')
        cls.service = Service.objects.create(code='ADMIN-CHECK', name='Test', name_fr='Test')
        cls.req = Request.objects.create(
            display_id='IBK-TEST', channel='IBTIKAR', requester=cls.owner,
            service=cls.service, status='DRAFT',
        )
        schema = schema_for_service(cls.service)
        cls.obj = IbtikarSubmission.objects.create(
            request=cls.req, schema=schema, schema_hash=schema_digest(schema),
            applicant={'declared_balance': '300'}, estimate={'total': '50'},
        )

    def edit(self, actor=None, **kwargs):
        return save_submission(
            req=self.req, service=self.service, schema=self.obj.schema,
            applicant=self.obj.applicant, parameters={}, samples=[], files={},
            draft=True, actor=actor, revision=self.obj.revision, **kwargs,
        )

    def test_archived_flag_alone_prevents_both_forms_and_code(self):
        Request.objects.filter(pk=self.req.pk).update(archived=True)
        self.client.force_login(self.ops)
        detail = self.client.get(reverse('ibtikar:detail', args=[self.req.pk]))
        self.assertFalse(detail.context['can_edit'] or detail.context['can_staff'])
        for view in ('edit', 'staff'):
            url = reverse('ibtikar:' + view, args=[self.req.pk])
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)
        with self.assertRaises(ValidationError):
            self.edit(self.ops)
        with self.assertRaises(ValidationError):
            save_staff(self.obj.pk, {'comment': 'later'}, self.ops, 1)
        Request.objects.filter(pk=self.req.pk).update(status='IBTIKAR_SUBMISSION_PENDING')
        self.client.force_login(self.owner)
        detail = self.client.get(reverse('ibtikar:detail', args=[self.req.pk]))
        self.assertFalse(detail.context['can_code'])
        with self.assertRaises(ValidationError):
            record_code(self.req, 'REF', self.owner)
        self.assertFalse(self.req.history.exists())
        self.assertFalse(self.obj.revisions.exists())

    def test_edit_requires_current_owner_or_authorized_admin(self):
        stranger = User.objects.create_user('another-applicant', role='CLIENT')
        for actor in (stranger, None):
            with self.subTest(actor=actor), self.assertRaises(ValidationError):
                self.edit(actor)
        self.assertEqual(self.edit(self.owner).revision, 2)

    def test_channel_service_and_staff_activity_are_rechecked(self):
        Request.objects.filter(pk=self.req.pk).update(channel='GENOCLAB')
        with self.assertRaises(ValidationError):
            self.edit(self.ops)
        with self.assertRaises(ValidationError):
            save_staff(self.obj.pk, {}, self.ops, 1)
        Request.objects.filter(pk=self.req.pk).update(channel='IBTIKAR', service=None)
        with self.assertRaises(ValidationError):
            self.edit(self.owner)
        self.ops.is_active = False
        with self.assertRaises(ValidationError):
            save_staff(self.obj.pk, {}, self.ops, 1)
        self.assertFalse(self.obj.revisions.exists())

    def test_guest_edit_requires_matching_token_and_preserves_valid_http_flow(self):
        token = uuid4()
        Request.objects.filter(pk=self.req.pk).update(
            submitted_as_guest=True, guest_token=token, requester=None,
        )
        with self.assertRaises(ValidationError):
            self.edit()
        with self.assertRaises(ValidationError):
            self.edit(guest_token=uuid4())
        response = self.client.post(reverse('ibtikar:guest_edit', args=[token]),
                                    posted(self.obj.applicant, {}, [], action='draft', revision=1))
        self.assertRedirects(response, reverse('ibtikar:guest_detail', args=[token]),
                             fetch_redirect_response=False)
        self.obj.refresh_from_db()
        self.assertEqual(self.obj.revision, 2)
        self.assertIsNone(self.obj.revisions.get().actor)

    def test_stale_draft_cannot_undo_submission(self):
        Request.objects.filter(pk=self.req.pk).update(status='SUBMITTED')
        with self.assertRaises(ValidationError):
            self.edit(self.owner)
        self.req.refresh_from_db()
        self.obj.refresh_from_db()
        self.assertEqual(self.req.status, 'SUBMITTED')
        self.assertEqual(self.obj.revision, 1)
        self.assertEqual(self.obj.estimate, {'total': '50'})
        self.assertFalse(self.obj.revisions.exists())

    def test_declaration_does_not_round_away_fractional_cents(self):
        self.obj.applicant['declared_balance'] = '12.345'
        with self.assertRaises(ValidationError):
            self.edit(self.owner)
        self.assertFalse(self.obj.revisions.exists())

    def test_tariff_cannot_exceed_model_precision_or_be_malformed(self):
        for amount in ('12.345', 'invalid', 'NaN', '-0.01'):
            with self.subTest(amount=amount), self.assertRaises(ValidationError):
                save_staff(self.obj.pk, {'validated_price': amount,
                            'price_justification': 'Verified amount'}, self.ops, 1)
        self.req.refresh_from_db()
        self.assertIsNone(self.req.admin_validated_price)
        self.assertFalse(self.obj.revisions.exists())

    def test_unrelated_staff_edit_keeps_original_price_approval(self):
        values = {'validated_price': '12.50', 'price_justification': 'Verified amount'}
        first = save_staff(self.obj.pk, values, self.ops, 1)
        updated = save_staff(self.obj.pk, {'comment': 'Received'}, self.other, 2)
        self.assertEqual(updated.estimate, first.estimate)
        updated = save_staff(self.obj.pk, {**values, 'validated_price': Decimal('12.5')}, self.other, 3)
        self.assertEqual(updated.estimate, first.estimate)
        self.assertEqual(updated.staff['operator_id'], self.other.pk)
        self.req.refresh_from_db()
        self.assertEqual(self.req.pricing, first.estimate)
        changed = save_staff(self.obj.pk, {'validated_price': '13.25'}, self.other, 4)
        self.assertEqual(changed.estimate['validated_by'], self.other.pk)
        self.assertEqual(changed.estimate['total'], '13.25')
        self.assertEqual(changed.revisions.get(revision=2).data['estimate'], first.estimate)
