"""Cross-device view, inventory boundaries and unchanged scheduling controls."""
from datetime import timedelta
from urllib.parse import urlencode
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from erp.models import (AuditEvent, EquipmentAuthorization, Location, LocationType, PlanningResource)
from erp.services.authorizations import decide_authorization
from erp.services.equipment_scope import scientific_equipment
from erp.services.planning import create_activity


@override_settings(SECURE_SSL_REDIRECT=False, STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class MatrixTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user('matrix-ops', role='PLATFORM_ADMIN')
        cls.member = User.objects.create_user('matrix-op', role='MEMBER', first_name='Alix', last_name='Test')
        cls.peer = User.objects.create_user('other-op', role='MEMBER', first_name='Bob', last_name='Exemple')
        cls.url = reverse('erp:equipment-matrix')
        cls.room = Location.objects.create(name='Salle A', code='LOCAL', kind=LocationType.objects.create(
            code='LAB', name='Laboratoire'))
        cls.device = PlanningResource.objects.create(kind='EQUIPMENT', code='EQ-01', name='Lecteur',
            name_en='Reader', name_ar='قارئ', location=cls.room, serial_number='SER-101')
        cls.desk = PlanningResource.objects.create(kind='EQUIPMENT', code='DSK-1', name='Desk')

    def setUp(self):
        self.client.force_login(self.manager)
        self.today = timezone.localdate()

    def row(self, code, *, days=None, active=True, available=True, start=-31, user=None):
        resource = PlanningResource.objects.create(kind='EQUIPMENT', name='Appareil ' + code,
                                                   code=code, active=available)
        return EquipmentAuthorization.objects.create(operator=user or self.member, resource=resource,
            active=active, granted_on=self.today + timedelta(days=start),
            valid_until=self.today + timedelta(days=days) if days is not None else None)

    def test_manager_access_readonly(self):
        self.assertEqual(self.client.post(self.url).status_code, 405)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(User.objects.create_user('matrix-super', role='SUPER_ADMIN'))
        response = self.client.get(self.url)
        self.assertContains(response, reverse('erp:authorization-register'))
        self.assertContains(response, 'AUTHORIZATION_EXPIRY')
        self.assertContains(response, 'ac-none')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertFalse(EquipmentAuthorization.objects.exists())

    def test_furniture_and_printers_remain_in_inventory_only(self):
        furniture = ['Bureau', 'Laboratory chemical storage cabinet\n – metal doors', 'Printer', 'Imprimante A4', 'MFP Printer – Kyocera',
                     'Laboratory Mobile Base Cabinets', 'Wall Cabinet - Glass Door', 'Armoire de rangement',
                     'Tall Cabinet - Solid Door', 'طابعة', 'مكتب', 'خزانة', 'Wall Cabinet with Glass Doors']
        science = ['Microbiological Safety Cabinet - Faster', 'Vertical Laminar Air Flow Cabinet',
                   'PCR UV Cabinet Workstation', 'Desktop Analyzer', 'Armoire de sécurité', 'Imprimante 3D',
                   'Équipement non désigné', 'Appareil de mesure avec imprimante']
        for i, name in enumerate(furniture + science):
            PlanningResource.objects.create(kind='EQUIPMENT', code=f'ART-{i}', name=name)
        in_scope = set(scientific_equipment().values_list('name', flat=True))
        self.assertEqual(in_scope, set(science) | {'Lecteur'})
        for url in [self.url, reverse('erp:equipment-authorizations')]:
            self.assertNotContains(self.client.get(url), self.desk.code)
        response = self.client.get(reverse('erp:planning-resources'))
        self.assertContains(response, self.desk.code)
        self.assertNotContains(response, '?equipment=' + str(self.desk.pk))
        self.assertContains(response, '?equipment=' + str(self.device.pk))
        access = reverse('erp:equipment-decision', args=[self.desk.pk, self.member.pk])
        self.assertEqual(self.client.get(access).status_code, 404)
        self.assertEqual(self.client.post(access, {'decision': 'grant','reason': 'QA','expected': 0}).status_code, 404)
        with self.assertRaises(ValidationError):
            decide_authorization(self.manager, resource_id=self.desk.pk, operator_id=self.member.pk,
                                 expected=0, grant=True, reason='QA')
        self.assertFalse(EquipmentAuthorization.objects.exists())

    def test_old_furniture_grant_can_only_be_withdrawn(self):
        record = EquipmentAuthorization.objects.create(operator=self.member, resource=self.desk)
        url = reverse('erp:equipment-decision', args=[self.desk.pk, self.member.pk])
        self.assertNotContains(self.client.get(self.url), self.desk.code)
        self.assertContains(self.client.get(reverse('erp:planning-resources')), url)
        result = self.client.post(url, {'decision': 'revoke', 'expected': 1, 'reason': 'QA'})
        self.assertRedirects(result, reverse('erp:planning-resources'))
        self.assertNotContains(self.client.get(url), 'id_reason')
        self.assertEqual(self.client.post(url, {'decision': 'grant', 'expected': 2, 'reason': 'QA'}).status_code, 400)
        record.refresh_from_db()
        self.assertFalse(record.active)
        self.assertTrue(AuditEvent.objects.filter(entity_id=record.pk, action='equipment_revoked').exists())

    def test_only_instruments_trigger_eligibility_checks(self):
        start = timezone.now()
        def reserve(items):
            return create_activity(self.manager, key=uuid4(), kind='ANALYSIS', title='QA',
                assignee=self.member, resources=items, starts_at=start, ends_at=start + timedelta(hours=1))
        with self.assertRaises(ValidationError) as exc:
            reserve([self.desk, self.device])
        self.assertIn('EQ-01', str(exc.exception))
        self.assertNotIn('DSK-1', str(exc.exception))
        self.assertEqual(reserve([self.desk]).resources.get(), self.desk)
        with self.assertRaises(ValidationError):
            reserve([self.desk])

    def test_states_filters_date_boundaries_and_totals(self):
        for code, days in [('NOW', 0), ('URG', 7), ('SOON', 30), ('LONG', 31), ('PAST', -1), ('OPEN', None)]:
            self.row(code, days=days)
        self.row('REVOKED', active=False, days=-2)
        self.row('OFFLINE', available=False)
        self.row('FUTURE', start=2)
        response = self.client.get(self.url)
        self.assertEqual(response.context['totals'],
            dict(active=5, soon=3, expired=1, revoked=1, blocked=1, future=1))
        self.assertContains(response, 'col=2')
        for state, count in response.context['totals'].items():
            subset = self.client.get(self.url, {'state':state})
            self.assertEqual(subset.context['columns'].paginator.count, count)
            self.assertNotContains(subset, 'Bob Exemple')
        soon = self.client.get(self.url, {'state':'soon'})
        self.assertContains(soon, 'ac-urgent', count=2)
        self.assertContains(soon, 'matrix-cell ac-soon', count=1)
        self.assertContains(soon, self.today.strftime('%d/%m/%Y'))
        future = self.client.get(self.url, {'state':'future'})
        device = future.context['columns'][0]
        self.assertContains(self.client.get(reverse('erp:equipment-authorizations'),
                                           {'equipment':device.pk}), 'À venir')
        self.assertContains(self.client.get(self.url, {'device':'OFFLINE'}), 'ac-blocked')
        self.assertEqual(self.client.get(self.url, {'state':'unknown'}).status_code, 400)

    def test_matrix_paging_and_named_search(self):
        for i in range(25):
            User.objects.create_user('extra' + str(i),role='MEMBER')
        for i in range(10):
            PlanningResource.objects.create(code=f'TEST-{i}', name=f'Other {i}', kind='EQUIPMENT')
        response = self.client.get(self.url, {'page':'2', 'col':'2'})
        self.assertEqual((len(response.context['page']),len(response.context['columns'])), (7,5))
        self.assertContains(response, 'col=1')
        for token in ('EQ-01','SER-101', 'Reader', 'قارئ','lecteur'):
            response = self.client.get(self.url, {'location':self.room.pk,'device':token,
                                                   'q':'#' + str(self.member.member_profile.pk)})
            self.assertContains(response,'Alix Test')
            self.assertNotContains(response,'Bob Exemple')
            self.assertEqual(response.context['columns'].paginator.count, 1)
        self.assertContains(self.client.get(self.url, {'device':'ZZMissing'}), 'Aucune correspondance')

    def test_opening_decision_returns_to_filtered_matrix(self):
        target = reverse('erp:equipment-decision', args=[self.device.pk,self.member.pk])
        query = {'matrix':'1','q':'Alix','device':'Lecteur','next':'https://example.invalid'}
        self.assertContains(self.client.get(self.url, {'q':'Alix'}), target)
        result = self.client.post(target + '?' + urlencode(query),
            {'reason':'QA','decision':'grant','expected':0}, follow=True)
        self.assertEqual(result.redirect_chain, [(self.url+'?q=Alix&device=Lecteur',302)])
        self.assertContains(result, 'matrix-cell ac-active')
        self.assertNotContains(result, 'Bob Exemple')
        auth = EquipmentAuthorization.objects.get()
        self.assertContains(self.client.get(reverse('erp:equipment-authorizations'),
                    {'equipment': self.device.pk}), reverse('erp:equipment-evidence', args=[auth.pk]))

    def test_bounded_queries_and_disjoint_results(self):
        self.row('QA1',days=15)
        self.row('QA2',days=2,user=self.peer)
        with CaptureQueriesContext(connection) as first:
            result = self.client.get(self.url, {'state':'soon'})
        self.assertContains(result, 'Hors filtre', count=2)
        for i in range(10):
            person = User.objects.create_user('extra'+str(i), role='MEMBER')
            self.row(f'R{i}',days=18,user=person)
        with CaptureQueriesContext(connection) as second:
            self.client.get(self.url, {'state':'soon'})
        self.assertLessEqual(len(second), len(first) + 1)
