from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.finance.models import Invoice
from apps.finance.services.invoices import (
    generate_draft_invoice,
    issue_invoice,
    record_payment,
)
from apps.jobs.models import Job
from apps.reports.services import (
    module_breakdown,
    on_time_stats,
    receivables_rows,
    repeat_customers,
    report_bounds,
    revenue_trend,
)

OVERVIEW_URL = reverse("reports:overview")


def _aware(day, hour: int = 10, minute: int = 0):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


def _complete(job, *, scheduled, started=None, arrived=None):
    Job.objects.filter(pk=job.pk).update(
        status=Job.Status.COMPLETED,
        scheduled_start=scheduled,
        started_at=started,
        arrival_at=arrived,
        completed_at=timezone.now(),
    )
    job.refresh_from_db()
    return job


@pytest.mark.django_db
def test_reports_page_requires_login():
    from django.test import Client

    response = Client().get(OVERVIEW_URL)
    assert response.status_code == 302


@pytest.mark.django_db
def test_reports_page_forbids_technicians(tech_client):
    assert tech_client.get(OVERVIEW_URL).status_code == 403


@pytest.mark.django_db
def test_reports_page_renders_for_owner(owner_client):
    response = owner_client.get(OVERVIEW_URL)
    assert response.status_code == 200
    assert "Reports" in response.content.decode()


@pytest.mark.django_db
def test_reports_page_renders_bengali(owner_client, owner):
    owner.language = "bn"
    owner.save(update_fields=["language"])
    response = owner_client.get(OVERVIEW_URL)
    assert response.status_code == 200
    assert "রিপোর্ট" in response.content.decode()


@pytest.mark.django_db
def test_module_breakdown_counts_jobs_and_revenue(job_creator, owner):
    today = timezone.localdate()
    done = job_creator(scheduled_start=None, labor_charge=Decimal("1000.00"))
    _complete(done, scheduled=_aware(today, 10))
    pending = job_creator(scheduled_start=None)
    Job.objects.filter(pk=pending.pk).update(
        scheduled_start=_aware(today, 14), status=Job.Status.CONFIRMED
    )
    issue_invoice(generate_draft_invoice(done, actor=owner), actor=owner)

    rows = module_breakdown(today, today)
    electrical = next(row for row in rows if row.name == "Electrical")
    assert electrical.completed == 1
    assert electrical.scheduled == 2
    assert electrical.revenue == Decimal("1000.00")


@pytest.mark.django_db
def test_on_time_stats_respect_arrival_grace(job_creator, settings_obj):
    settings_obj.arrival_grace_minutes = 15
    settings_obj.save()
    today = timezone.localdate()
    on_time = _complete(
        job_creator(scheduled_start=None),
        scheduled=_aware(today, 10),
        started=_aware(today, 10, 10),
    )
    late = _complete(
        job_creator(scheduled_start=None),
        scheduled=_aware(today, 12),
        started=_aware(today, 12, 20),
    )
    unknown = _complete(job_creator(scheduled_start=None), scheduled=_aware(today, 15))

    stats = on_time_stats(today, today)

    assert {on_time.pk, late.pk, unknown.pk}
    assert stats.total == 3
    assert stats.on_time == 1
    assert stats.late == 1
    assert stats.unknown == 1
    assert stats.rate == 33


@pytest.mark.django_db
def test_receivables_rows_exclude_drafts_and_paid_invoices(job_creator, owner):
    today = timezone.localdate()
    draft_job = job_creator(scheduled_start=None)
    generate_draft_invoice(draft_job, actor=owner)

    open_job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    open_invoice = issue_invoice(generate_draft_invoice(open_job, actor=owner), actor=owner)
    Invoice.objects.filter(pk=open_invoice.pk).update(due_date=today - timedelta(days=4))

    paid_job = job_creator(scheduled_start=None, labor_charge=Decimal("300.00"))
    paid_invoice = issue_invoice(generate_draft_invoice(paid_job, actor=owner), actor=owner)
    record_payment(paid_invoice, amount=Decimal("300.00"), actor=owner)

    rows = receivables_rows(limit=None)

    assert [row.invoice.pk for row in rows] == [open_invoice.pk]
    assert rows[0].days_overdue == 4
    assert rows[0].is_overdue is True
    assert rows[0].invoice.balance == Decimal("500.00")


@pytest.mark.django_db
def test_repeat_customers_need_two_completed_jobs(job_creator, customer):
    today = timezone.localdate()
    first = _complete(job_creator(scheduled_start=None), scheduled=_aware(today, 9))
    assert repeat_customers() == []

    _complete(job_creator(scheduled_start=None), scheduled=_aware(today, 13))

    rows = repeat_customers()
    assert len(rows) == 1
    assert rows[0].customer == customer
    assert rows[0].completed_jobs == 2
    assert first.customer == customer


@pytest.mark.django_db
def test_revenue_trend_has_six_monthly_points(owner):
    today = timezone.localdate()
    points = revenue_trend(months=6, end=today)
    assert len(points) == 6
    assert points[-1].month == today.replace(day=1)
    assert all(point.revenue == Decimal("0") for point in points)


@pytest.mark.django_db
def test_revenue_trend_counts_invoices_and_renders_page(owner_client, job_creator, owner):
    """Regression: ``TruncMonth`` on a DateField returns ``date``, not ``datetime``."""
    job = job_creator(labor_charge=Decimal("500.00"))
    issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)

    today = timezone.localdate()
    points = revenue_trend(months=6, end=today)
    assert points[-1].month == today.replace(day=1)
    assert sum(point.revenue for point in points) > Decimal("0")

    response = owner_client.get(OVERVIEW_URL)
    assert response.status_code == 200


@pytest.mark.django_db
def test_jobs_csv_export_is_audited(owner_client, job_creator):
    today = timezone.localdate()
    job = job_creator(scheduled_start=None)
    Job.objects.filter(pk=job.pk).update(scheduled_start=_aware(today, 10))
    job.refresh_from_db()

    response = owner_client.get(reverse("reports:export_jobs"))

    assert response.status_code == 200
    assert "text/csv" in response["Content-Type"]
    body = response.content.decode("utf-8")
    assert job.job_number in body
    audit = AuditLog.objects.filter(action=AuditLog.Action.EXPORT).latest("id")
    assert audit.entity_type == "report"
    assert audit.entity_id == "jobs"
    assert audit.after["rows"] == 1


@pytest.mark.django_db
def test_csv_export_neutralises_formula_cells(owner_client, job_creator, customer):
    from apps.customers.models import Customer

    today = timezone.localdate()
    Customer.objects.filter(pk=customer.pk).update(name="=HYPERLINK(1)")
    job = job_creator(customer=customer, scheduled_start=None)
    Job.objects.filter(pk=job.pk).update(scheduled_start=_aware(today, 10))

    response = owner_client.get(reverse("reports:export_jobs"))

    assert "'=HYPERLINK(1)" in response.content.decode("utf-8")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "name",
    ["export_jobs", "export_invoices", "export_expenses", "export_receivables"],
)
def test_exports_require_owner(tech_client, name):
    response = tech_client.get(reverse(f"reports:{name}"))
    assert response.status_code == 403


@pytest.mark.django_db
def test_report_bounds_reject_inverted_period():
    today = timezone.localdate()
    with pytest.raises(ValueError):
        report_bounds(today, today - timedelta(days=1))
