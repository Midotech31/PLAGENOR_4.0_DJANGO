"""A staff member can distinguish request prerequisites from individual eligibility."""
from django.contrib.messages import get_messages
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import Technique, User
from core.ibtikar.models import IbtikarSubmission
from core.models import Invoice, Request, Service
from notifications.models import Notification


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class AssignmentDiagnosticTests(TestCase):
    def setUp(self):
        self.ops = User.objects.create_user('diagnostic-ops', role='PLATFORM_ADMIN')
        self.member = User.objects.create_user('diagnostic-member', role='MEMBER',
                                               first_name='Fiction', last_name='Test').member_profile
        self.service = Service.objects.create(code='EGTP-Lyoph', name_fr='Service fictif')
        self.member.techniques.add(Technique.objects.create(name_fr=self.service.code))
        self.req = Request.objects.create(display_id='SYN-1', service=self.service, channel='IBTIKAR',
                                          status='IBTIKAR_CODE_SUBMITTED')
        self.detail = reverse('dashboard:admin_request_detail', args=[self.req.pk])
        self.assign = reverse('dashboard:admin_assign', args=[self.req.pk])
        self.index = reverse('dashboard:admin_ops')
        self.client.force_login(self.ops)

    def assert_blocked(self, reason):
        for url in [self.detail, self.index]:
            page = self.client.get(url)
            self.assertContains(page, reason)
            self.assertNotContains(page, f'action="{self.assign}"')
            self.assertNotContains(page, 'Aucun analyste éligible pour le moment.')
        # A stale page cannot override the decision; no side effects or load changes.
        response = self.client.post(self.assign, {'member_id': self.member.pk})
        self.assertIn(reason, ' '.join(str(m) for m in get_messages(response.wsgi_request)))
        self.req.refresh_from_db()
        self.member.refresh_from_db()
        self.assertIsNone(self.req.assigned_to_id)
        self.assertEqual(self.member.current_load, 0)
        self.assertFalse(self.req.history.exists())
        self.assertFalse(Notification.objects.filter(request=self.req).exists())

    def test_ibtikar_form_and_technical_blockers_are_not_analyst_faults(self):
        form = IbtikarSubmission.objects.create(request=self.req)
        self.assert_blocked('Le formulaire et son tarif doivent être validés avant cette étape.')
        form.submitted_at, form.estimate = timezone.now(), {'total': 0}
        form.save()
        self.assert_blocked('La compatibilité technique doit être validée par PLAGENOR.')
        form.staff = {'technical_validation': 'accepted'}
        form.save()
        self.assertContains(self.client.get(self.detail), f'action="{self.assign}"')
        self.client.post(self.assign, {'member_id': self.member.pk})
        self.req.refresh_from_db()
        self.assertEqual(self.req.assigned_to, self.member)

    def test_genoclab_cancelled_invoice_blocks_but_active_unpaid_invoice_allows(self):
        self.req.channel, self.req.status = 'GENOCLAB', 'INVOICE_GENERATED'
        self.req.save()
        Invoice.objects.create(request=self.req, invoice_number='OLD', cancelled_at=timezone.now())
        self.assert_blocked('Une facture active doit être émise avant cette étape.')
        Invoice.objects.create(request=self.req, invoice_number='NEW', payment_status='PENDING')
        for url in [self.detail, self.index]:
            self.assertContains(self.client.get(url), f'action="{self.assign}"')
        self.client.post(self.assign, {'member_id': self.member.pk})
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'ASSIGNED')

    def test_identical_names_have_distinct_ids_without_exposing_email_or_login(self):
        other = User.objects.create_user('diagnostic-duplicate', role='MEMBER', is_active=False,
                                         first_name='Fiction', last_name='Test', email='second@example.invalid')
        page = self.client.get(self.detail)
        self.assertContains(page, f'Fiction Test (#{self.member.pk})')
        self.assertContains(page, f'Fiction Test (#{other.member_profile.pk})')
        self.assertContains(page, 'Compte désactivé.')
        self.assertContains(page, 'Éligible')
        self.assertNotContains(page, other.username)
        self.assertNotContains(page, other.email)
        self.assertFalse(self.req.history.exists())
        self.req.archived = True
        self.req.save()
        page = self.client.get(self.detail)
        self.assertContains(page, 'Affectation indisponible à cette étape.')
        self.assertNotContains(page, f'action="{self.assign}"')
        self.client.force_login(self.member.user)
        self.assertEqual(self.client.get(self.detail).status_code, 403)

    def test_both_channels_use_bounded_document_queries_in_the_queue(self):
        self.client.get(self.index)
        with CaptureQueriesContext(connection) as baseline:
            self.client.get(self.index)
        for i in range(20):
            req = Request.objects.create(display_id=f'SYN-Q{i}', service=self.service,
                                         channel='IBTIKAR' if i % 2 else 'GENOCLAB',
                                         status='IBTIKAR_CODE_SUBMITTED' if i % 2 else 'INVOICE_GENERATED')
            if i % 2:
                IbtikarSubmission.objects.create(request=req)
        with CaptureQueriesContext(connection) as expanded:
            page = self.client.get(self.index)
        requests = page.context['assignable_requests']
        self.assertEqual(len(requests), 21)
        self.assertEqual(sum(bool(req.assignment_blocker) for req in requests), 20)
        self.assertContains(page, 'Le formulaire et son tarif doivent être validés')
        self.assertContains(page, 'Une facture active doit être émise')
        self.assertLessEqual(len(expanded), len(baseline) + 2)

    def test_missing_profiles_visible_only_to_existing_account_administrators(self):
        orphan = User.objects.create_user('legacy-orphan', role='MEMBER', first_name='Profil', last_name='Absent',
                                          email='orphan@example.invalid')
        orphan.member_profile.delete()
        label = f'Profil Absent (#{orphan.pk})'
        self.assertNotContains(self.client.get(self.detail), label)
        self.client.force_login(User.objects.create_user('diagnostic-super', role='SUPER_ADMIN'))
        page = self.client.get(self.detail)
        self.assertContains(page, label)
        self.assertContains(page, 'Profil : Absent')
        self.assertNotContains(page, orphan.email)
        self.assertNotContains(page, orphan.username)
        self.assertFalse(User.objects.filter(pk=orphan.pk, member_profile__isnull=False).exists())

    def test_message_translations_for_genoclab_and_no_disabled_forms_to_submit(self):
        self.req.channel, self.req.status = 'GENOCLAB', 'INVOICE_GENERATED'
        self.req.save()
        for language, message in [('en', 'An active invoice must be issued before this step.'),
                                  ('ar', 'يجب إصدار فاتورة سارية قبل هذه الخطوة.')]:
            with self.subTest(language=language):
                self.client.cookies['django_language'] = language
                page = self.client.get(self.detail)
                self.assertContains(page, message)
                self.assertNotContains(page, f'action="{self.assign}"')
