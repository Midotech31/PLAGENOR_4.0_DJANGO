# core/productivity.py — PLAGENOR 4.0 Productivity Engine (Django ORM)

from __future__ import annotations

from datetime import timedelta

from django.db.models import Count, F, Q

from accounts.models import MemberProfile
from core.models import Request

# SLA defaults (days)
SLA_DAYS_IBTIKAR = 30
SLA_DAYS_GENOCLAB = 21

IN_PROGRESS = ('ANALYSIS_STARTED', 'ANALYSIS_FINISHED', 'SAMPLE_RECEIVED')

# Score thresholds
SCORE_EXCELLENT = 85
SCORE_GOOD = 70
SCORE_NORMAL = 50

# `icon` values map to icon names in core/templatetags/icons.py
PERFORMANCE_LEVELS = [
    {'key': 'fire', 'icon': 'flame', 'label_fr': 'Le plus rapide', 'label_en': 'Fastest', 'min_score': 90},
    {'key': 'very_good', 'icon': 'star', 'label_fr': 'Très bien', 'label_en': 'Very Good', 'min_score': 75},
    {'key': 'good', 'icon': 'thumbs-up', 'label_fr': 'Bien', 'label_en': 'Good', 'min_score': 60},
    {'key': 'not_bad', 'icon': 'smile', 'label_fr': 'Pas mal', 'label_en': 'Not Bad', 'min_score': 0},
]


def get_performance_level(score: float) -> dict:
    for level in PERFORMANCE_LEVELS:
        if score >= level['min_score']:
            return level
    return PERFORMANCE_LEVELS[-1]


def get_productivity_status(score: float) -> str:
    if score >= SCORE_EXCELLENT:
        return 'EXCELLENT'
    elif score >= SCORE_GOOD:
        return 'GOOD'
    elif score >= SCORE_NORMAL:
        return 'NORMAL'
    return 'LOW'


def compute_member_productivity(member_profile: MemberProfile) -> dict:
    """Compute productivity metrics for a member."""
    assigned = Request.objects.filter(assigned_to=member_profile)
    total = assigned.count()
    completed_qs = assigned.filter(status='COMPLETED')
    completed = completed_qs.count()
    in_progress = assigned.filter(status__in=IN_PROGRESS).count()

    # On-time rate
    on_time = 0
    for r in completed_qs.iterator():
        sla = SLA_DAYS_IBTIKAR if r.channel == 'IBTIKAR' else SLA_DAYS_GENOCLAB
        days = (r.updated_at - r.created_at).days
        if days <= sla:
            on_time += 1

    return _metrics(member_profile.pk, total, completed, in_progress, on_time)


def _metrics(member_id, total, completed, in_progress, on_time):
    completion_rate = (completed / total * 100) if total > 0 else 50.0
    on_time_rate = (on_time / completed * 100) if completed else 50.0

    score = round(completion_rate * 0.6 + on_time_rate * 0.4, 1)
    score = max(0, min(100, score))

    status = get_productivity_status(score)

    return {
        'member_id': member_id,
        'total_assigned': total,
        'completed': completed,
        'in_progress': in_progress,
        'completion_rate': round(completion_rate, 1),
        'on_time_rate': round(on_time_rate, 1),
        'score': score,
        'status': status,
        'level': get_performance_level(score),
    }


def recalculate_member(member_profile: MemberProfile) -> dict:
    """Recalculate and save productivity for a single member."""
    metrics = compute_member_productivity(member_profile)
    member_profile.productivity_score = metrics['score']
    member_profile.productivity_status = metrics['status']
    member_profile.save(update_fields=['productivity_score', 'productivity_status'])
    return metrics


def recalculate_all() -> list:
    """Recalculate productivity for all members."""
    results = []
    for mp in MemberProfile.objects.all():
        r = recalculate_member(mp)
        results.append(r)
    return results


def get_all_productivity_stats() -> list:
    """Get productivity stats for all members (dashboard display)."""
    completed = Q(assigned_requests__status='COMPLETED')
    ibtikar = Q(assigned_requests__channel='IBTIKAR')
    # Match timedelta.days <= SLA, including the last fractional day.
    on_time = (
        (ibtikar & Q(elapsed__lt=timedelta(days=SLA_DAYS_IBTIKAR + 1)))
        | (~ibtikar & Q(elapsed__lt=timedelta(days=SLA_DAYS_GENOCLAB + 1)))
    )
    members = MemberProfile.objects.select_related('user').alias(
        elapsed=F('assigned_requests__updated_at') - F('assigned_requests__created_at'),
    ).annotate(
        total_count=Count('assigned_requests'),
        done_count=Count('assigned_requests', filter=completed),
        active_count=Count('assigned_requests', filter=Q(assigned_requests__status__in=IN_PROGRESS)),
        timely_count=Count('assigned_requests', filter=completed & on_time),
    )
    return [
        dict(_metrics(mp.pk, mp.total_count, mp.done_count, mp.active_count, mp.timely_count),
             name=mp.user.get_full_name())
        for mp in members
    ]
