from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.finance.models import Invoice
from apps.finance.services.invoices import generate_draft_invoice, issue_invoice
from apps.jobs.models import Job
from apps.reports.services import (
    callback_stats,
    receivable_aging,
    repair_time_stats,
    technician_scorecard,
    warranties_expiring,
)

pytestmark = pytest.mark.django_db


def _aware(day, hour: int = 10, minute: int = 0):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


def _complete(job, *, scheduled, started=None, arrived=None, completed=None):
    Job.objects.filter(pk=job.pk).update(
        status=Job.Status.COMPLETED,
        scheduled_start=scheduled,
        started_at=started,
        arrival_at=arrived,
        completed_at=completed or _aware(timezone.localdate(), 12),
    )
    job.refresh_from_db()
    return job


def test_technician_scorecard_splits_on_time_late_and_revenue(job_creator, owner, technician):
    today = timezone.localdate()
    on_time_job = _complete(
        job_creator(scheduled_start=None, technician=technician, labor_charge=Decimal("500.00")),
        scheduled=_aware(today, 10),
        started=_aware(today, 10, 5),
    )
    _complete(
        job_creator(scheduled_start=None, technician=technician, labor_charge=Decimal("300.00")),
        scheduled=_aware(today, 12),
        started=_aware(today, 12, 30),
    )
    issue_invoice(generate_draft_invoice(on_time_job, actor=owner), actor=owner)

    rows = technician_scorecard(today, today)

    assert len(rows) == 1
    row = rows[0]
    assert row.employee == technician
    assert row.completed == 2
    assert row.on_time == 1
    assert row.late == 1
    assert row.on_time_rate == 50
    assert row.revenue == Decimal("500.00")


def test_callback_stats_count_warranty_visits(job_creator, owner):
    today = timezone.localdate()
    original = _complete(
        job_creator(scheduled_start=None),
        scheduled=_aware(today, 9),
        started=_aware(today, 9),
    )
    _complete(
        job_creator(scheduled_start=None, is_warranty=True, warranty_of_job=original),
        scheduled=_aware(today, 11),
        started=_aware(today, 11),
    )
    _complete(
        job_creator(scheduled_start=None),
        scheduled=_aware(today, 14),
        started=_aware(today, 14),
    )

    stats = callback_stats(today, today)

    assert stats.completed == 3
    assert stats.warranty_visits == 1
    assert stats.rate == 33


def test_repair_time_averages_started_to_completed(job_creator):
    today = timezone.localdate()
    _complete(
        job_creator(scheduled_start=None),
        scheduled=_aware(today, 9),
        started=_aware(today, 10),
        completed=_aware(today, 10, 30),
    )
    _complete(
        job_creator(scheduled_start=None),
        scheduled=_aware(today, 9),
        started=_aware(today, 11),
        completed=_aware(today, 11, 45),
    )
    _complete(
        job_creator(scheduled_start=None),
        scheduled=_aware(today, 9),
    )

    stats = repair_time_stats(today, today)

    assert stats.jobs == 2
    assert stats.average_minutes == 38


def test_receivable_aging_buckets_open_invoices(job_creator, owner):
    today = timezone.localdate()
    for days_ago, labor in [(0, "100.00"), (10, "200.00"), (45, "300.00"), (90, "400.00")]:
        job = job_creator(scheduled_start=None, labor_charge=Decimal(labor))
        invoice = issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)
        Invoice.objects.filter(pk=invoice.pk).update(due_date=today - timedelta(days=days_ago))

    buckets = {bucket.key: bucket for bucket in receivable_aging()}

    assert buckets["current"].count == 1
    assert buckets["1_30"].total == Decimal("200.00")
    assert buckets["31_60"].total == Decimal("300.00")
    assert buckets["61_plus"].count == 1
    assert buckets["61_plus"].total == Decimal("400.00")


def test_warranties_expiring_only_lists_upcoming_jobs(job_creator):
    today = timezone.localdate()
    soon = job_creator(scheduled_start=None)
    later = job_creator(scheduled_start=None)
    Job.objects.filter(pk=soon.pk).update(warranty_ends_on=today + timedelta(days=5))
    Job.objects.filter(pk=later.pk).update(warranty_ends_on=today + timedelta(days=60))

    rows = warranties_expiring()

    assert [job.pk for job in rows] == [soon.pk]


def test_reports_page_shows_operational_sections(owner_client, job_creator, owner):
    today = timezone.localdate()
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    _complete(job, scheduled=_aware(today, 10), started=_aware(today, 10))
    issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)

    response = owner_client.get(reverse("reports:overview"))

    assert response.status_code == 200
    body = response.content.decode()
    assert "Technician performance" in body
    assert "Callback rate" in body
    assert "Warranty ending soon" in body
