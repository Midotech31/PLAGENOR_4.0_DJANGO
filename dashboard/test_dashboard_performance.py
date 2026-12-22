"""Real dashboard metrics and bounded aggregate query work."""
from datetime import timedelta
import json
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import MemberProfile, Technique, User
from core.models import Request


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class OperationalDashboardMetricsTests(TestCase):
    def test_metrics_preserve_all_channels_states_and_rating_distribution(self):
        user = User.objects.create_user('ops-metrics', role='PLATFORM_ADMIN')
        self.client.force_login(user)
        Request.objects.bulk_create([
            Request(display_id='METRIC-' + str(i), channel=channel, status=status,
                    service_rating=rating)
            for i, (channel, status, rating) in enumerate([
                ('IBTIKAR', 'SUBMITTED', 1), ('IBTIKAR', 'COMPLETED', 5),
                ('GENOCLAB', 'REPORT_UPLOADED', 5), ('GENOCLAB', 'CANCELLED', None),
                ('GENOCLAB', 'VALIDATION_PEDAGOGIQUE', 3),
            ])
        ])
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse('dashboard:admin_ops'))
        self.assertEqual(response.status_code, 200)
        for key, value in {
            'total_requests': 5, 'pending_count': 3, 'ibtikar_count': 2,
            'genoclab_count': 3, 'completed_count': 1, 'total_ratings': 4,
            'avg_rating': 3.5, 'rating_distribution': {1: 1, 2: 0, 3: 1, 4: 0, 5: 2},
            'rating_percentages': {1: 25.0, 2: 0.0, 3: 25.0, 4: 0.0, 5: 50.0},
        }.items():
            self.assertEqual(response.context[key], value)
        table = connection.ops.quote_name(Request._meta.db_table)
        metrics = [q['sql'] for q in queries if table in q['sql']
                   and 'COUNT(' in q['sql'].upper() and 'GROUP BY' not in q['sql'].upper()]
        print('OPS_METRICS_QUERY_EVIDENCE=' + json.dumps({
            'request_metric_queries': len(metrics), 'http_queries': len(queries),
            'database': connection.vendor, 'requests': 5,
        }, sort_keys=True))
        # Includes three other budget/template counts, alongside the two grouped
        # metric queries. Before consolidation this HTTP request needed 14.
        self.assertLessEqual(len(metrics), 5)

    def test_productivity_matches_individual_metrics_on_deadlines_and_empty_workloads(self):
        from core.productivity import compute_member_productivity, get_all_productivity_stats

        members = [User.objects.create_user(f'rate-{i}', role='MEMBER', first_name=f'Test {i}').member_profile
                   for i in range(4)]
        now = timezone.now()
        for i, (number, channel, status, hours) in enumerate([
            (0, 'IBTIKAR', 'COMPLETED', 31 * 24 - 1),
            (0, 'IBTIKAR', 'COMPLETED', 31 * 24),
            (0, 'GENOCLAB', 'ANALYSIS_STARTED', 0),
            (1, 'GENOCLAB', 'COMPLETED', 22 * 24 - 1),
            (1, 'GENOCLAB', 'COMPLETED', 22 * 24),
            (1, 'IBTIKAR', 'CANCELLED', 0),
            (2, 'GENOCLAB', 'SAMPLE_RECEIVED', 0),
            (2, 'IBTIKAR', 'ANALYSIS_FINISHED', 0),
        ]):
            req = Request.objects.create(display_id=f'RATE-{i}', assigned_to=members[number],
                                         channel=channel, status=status)
            Request.objects.filter(pk=req.pk).update(created_at=now - timedelta(hours=hours), updated_at=now)
        expected = {m.pk: dict(compute_member_productivity(m), name=m.user.get_full_name())
                    for m in members}
        with CaptureQueriesContext(connection) as queries:
            result = get_all_productivity_stats()
        self.assertEqual({r['member_id']: r for r in result}, expected)
        self.assertEqual(expected[members[0].pk]['on_time_rate'], 50.0)
        self.assertEqual(expected[members[1].pk]['on_time_rate'], 50.0)
        self.assertEqual(len(queries), 1)

    def test_superadmin_techniques_and_productivity_are_batched(self):
        self.client.force_login(User.objects.create_user('perf-admin', role='SUPER_ADMIN'))
        techniques = [Technique.objects.create(name_fr=f'PERF-{i}') for i in range(3)]
        members = [User.objects.create_user(f'perf-{i}', role='MEMBER').member_profile
                   for i in range(4)]
        members[0].techniques.add(techniques[0])
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse('dashboard:superadmin'))
        self.assertContains(response, f'name="techniques" value="{techniques[0].pk}" checked', count=1)
        through = connection.ops.quote_name(MemberProfile.techniques.through._meta.db_table)
        lookups = sum(through in q['sql'] for q in queries)
        print(f'SUPERADMIN_QUERIES total={len(queries)} techniques={lookups}')
        self.assertEqual(lookups, 1)

    def test_request_observers_exclude_assignee_and_existing_observers_in_one_lookup(self):
        self.client.force_login(User.objects.create_user('perf-ops', role='PLATFORM_ADMIN'))
        members = [User.objects.create_user(f'watch-{i}', role='MEMBER').member_profile
                   for i in range(4)]
        req = Request.objects.create(display_id='WATCH-1', channel='IBTIKAR', status='ASSIGNED',
                                     assigned_to=members[0])
        req.informed_members.add(members[1])
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse('dashboard:admin_request_detail', args=[req.pk]))
        self.assertContains(response, 'value="remove"')
        add = response.content.decode().split('value="add">', 1)[1].split('</select>', 1)[0]
        for i, member in enumerate(members):
            self.assertEqual(f'option value="{member.pk}"' in add, i >= 2)
        through = connection.ops.quote_name(Request.informed_members.through._meta.db_table)
        lookups = sum(through in q['sql'] for q in queries)
        print(f'OBSERVER_QUERIES total={len(queries)} observers={lookups}')
        self.assertEqual(lookups, 1)

    def test_empty_dashboard_preserves_zero_values_and_default_bar_scales(self):
        user = User.objects.create_user('ops-empty-metrics', role='PLATFORM_ADMIN')
        self.client.force_login(user)
        response = self.client.get(reverse('dashboard:admin_ops'))
        for key in ('total_requests', 'pending_count', 'ibtikar_count', 'genoclab_count',
                    'completed_count', 'total_ratings', 'avg_rating'):
            self.assertEqual(response.context[key], 0)
        self.assertEqual(response.context['rating_distribution'], dict.fromkeys(range(1, 6), 0))
        self.assertEqual(response.context['rating_percentages'], dict.fromkeys(range(1, 6), 0))
