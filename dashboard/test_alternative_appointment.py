"""Alternative appointment proposals from both intake channels."""
from datetime import timedelta
from unittest.mock import patch

from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import Request, Service
from notifications.models import Notification


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class AlternativeAppointmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.analyst = User.objects.create_user(username='appointment-analyst', role='MEMBER')
        cls.service = Service.objects.create(code='ALT', name_fr='Prestation synthétique')
        cls.tomorrow = timezone.localdate() + timedelta(days=1)
        cls.proposal = {'alt_date': cls.tomorrow.isoformat(), 'alt_note': 'Autre créneau'}
        cls.cases = []
        for channel, role in [('IBTIKAR', 'REQUESTER'), ('GENOCLAB', 'CLIENT')]:
            owner = User.objects.create_user(username='appointment-' + role, role=role)
            req = Request.objects.create(
                requester=owner, assigned_to=cls.analyst.member_profile, service=cls.service,
                channel=channel, status='APPOINTMENT_PROPOSED', display_id='ALT-' + channel,
                appointment_date=cls.tomorrow + timedelta(days=1), title='Test',
            )
            url = reverse(f'dashboard:{role.lower()}_alt_date', args=[req.pk])
            cls.cases.append((owner, req, url))

    def test_proposal_replay_is_a_noop_but_a_changed_note_is_recorded(self):
        for owner, req, url in self.cases:
            with self.subTest(channel=req.channel):
                self.client.force_login(owner)
                for _ in range(2):
                    self.assertEqual(self.client.post(url, self.proposal).status_code, 302)
                req.refresh_from_db()
                self.assertEqual(req.alt_date_proposed, self.tomorrow)
                self.assertEqual(req.status, 'APPOINTMENT_PROPOSED')
                self.assertFalse(req.appointment_confirmed)
                self.assertEqual(req.comments.filter(author=owner).count(), 1)
                alerts = Notification.objects.filter(request=req, user=self.analyst)
                self.assertEqual(alerts.count(), 1)
                self.client.post(url, {**self.proposal, 'alt_note': 'Note corrigée'})
                req.refresh_from_db()
                self.assertEqual(req.alt_date_note, 'Note corrigée')
                self.assertEqual(req.comments.count(), 2)
                self.assertEqual(alerts.count(), 2)

    def test_stale_and_invalid_submissions_leave_no_effects(self):
        yesterday = (timezone.localdate() - timedelta(days=1)).isoformat()
        for owner, req, url in self.cases:
            self.client.force_login(owner)
            for changes, day in [
                ({'status': 'CLOSED'}, self.proposal['alt_date']),
                ({'archived': True}, self.proposal['alt_date']),
                ({'appointment_confirmed': True}, self.proposal['alt_date']),
                ({'appointment_date': None}, self.proposal['alt_date']),
                ({}, yesterday), ({}, 'invalid'), ({}, ''),
            ]:
                with self.subTest(channel=req.channel, changes=changes, day=day), transaction.atomic():
                    if changes:
                        Request.objects.filter(pk=req.pk).update(**changes)
                    self.client.post(url, {'alt_date': day, 'alt_note': 'Stale'})
                    saved = Request.objects.get(pk=req.pk)
                    self.assertIsNone(saved.alt_date_proposed)
                    self.assertFalse(saved.comments.exists())
                    self.assertFalse(Notification.objects.filter(request=req).exists())
                    transaction.set_rollback(True)

    def test_dashboard_and_detail_only_offer_alternatives_for_pending_proposals(self):
        for owner, req, url in self.cases:
            self.client.force_login(owner)
            role = owner.role.lower()
            pages = [reverse('dashboard:' + role),
                     reverse(f'dashboard:{role}_request_detail', args=[req.pk])]
            for page in pages:
                self.assertContains(self.client.get(page), url)
            for status, archived in [('ASSIGNED', False), ('APPOINTMENT_PROPOSED', True)]:
                with self.subTest(channel=req.channel, status=status, archived=archived):
                    req.status, req.archived = status, archived
                    req.save()
                    for page in pages:
                        self.assertNotContains(self.client.get(page), url)

    def test_owner_and_channel_are_both_required(self):
        for owner, req, url in self.cases:
            self.client.force_login(owner)
            other = next(row[0] for row in self.cases if row[0] != owner)
            wrong_url = reverse(f'dashboard:{other.role.lower()}_alt_date', args=[req.pk])
            self.assertEqual(self.client.post(wrong_url, self.proposal).status_code, 404)
            self.client.force_login(other)
            self.assertEqual(self.client.post(url, self.proposal).status_code, 404)
            self.assertFalse(req.comments.exists())

    def test_failed_notification_rolls_back_date_and_comment(self):
        for owner, req, url in self.cases:
            with self.subTest(channel=req.channel):
                self.client.force_login(owner)
                with patch.object(Notification.objects, 'create', side_effect=RuntimeError('rollback')):
                    with self.assertRaises(RuntimeError):
                        self.client.post(url, self.proposal)
                req.refresh_from_db()
                self.assertIsNone(req.alt_date_proposed)
                self.assertFalse(req.comments.exists())
