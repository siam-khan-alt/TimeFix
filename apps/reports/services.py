"""Operational reports (ROADMAP Phase 5, FINANCE.md §7).

Every figure is derived from source rows at request time; there are no stored
aggregates. Revenue follows invoice issue dates, cash follows payment dates and
direct costs follow the job's invoice period, exactly like the financial
summary (``apps.finance.services.reports``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Avg, Count, Max, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.core.models import BusinessSettings
from apps.finance.models import Invoice
from apps.finance.services.reports import (
    BILLED_STATUSES,
    expense_breakdown,
    period_summary,
)
from apps.followups.models import Complaint, Feedback, FollowUp
from apps.jobs.models import Job

ZERO = Decimal("0")


def report_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """Validate a period and return aware datetimes [start, end + 1 day)."""
    if end < start:
        raise ValueError("Report end cannot be before the report start.")
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(start, time.min), tz),
        timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), tz),
    )


@dataclass(frozen=True)
class ModuleRow:
    name: str
    completed: int
    scheduled: int
    revenue: Decimal


@dataclass(frozen=True)
class OnTimeStats:
    total: int
    on_time: int
    late: int
    unknown: int

    @property
    def rate(self) -> int:
        if not self.total:
            return 0
        return round(self.on_time * 100 / self.total)


@dataclass(frozen=True)
class RepeatCustomerRow:
    customer: object
    completed_jobs: int
    last_completed: datetime | None


@dataclass(frozen=True)
class ReceivableRow:
    invoice: Invoice
    days_overdue: int

    @property
    def is_overdue(self) -> bool:
        return self.days_overdue > 0


@dataclass(frozen=True)
class OperationsSnapshot:
    pending_follow_ups: int
    overdue_follow_ups: int
    due_today: int
    warranty_pending: int
    open_complaints: int
    complaints_by_severity: list[tuple[str, int]]
    feedback_average: Decimal | None
    feedback_count: int


@dataclass(frozen=True)
class MonthPoint:
    month: date
    revenue: Decimal
    completed_jobs: int


def module_breakdown(start: date, end: date) -> list[ModuleRow]:
    """Jobs and invoiced revenue per service module for the period."""
    start_dt, end_dt = report_bounds(start, end)
    scheduled = {
        row["service_module__name"]: row["total"]
        for row in Job.objects.filter(scheduled_start__gte=start_dt, scheduled_start__lt=end_dt)
        .values("service_module__name")
        .annotate(total=Count("id"))
    }
    completed = {
        row["service_module__name"]: row["total"]
        for row in Job.objects.filter(
            status=Job.Status.COMPLETED,
            completed_at__gte=start_dt,
            completed_at__lt=end_dt,
        )
        .values("service_module__name")
        .annotate(total=Count("id"))
    }
    revenue = {
        row["job__service_module__name"]: row["total"] or ZERO
        for row in Invoice.objects.filter(
            status__in=BILLED_STATUSES, issue_date__range=(start, end)
        )
        .values("job__service_module__name")
        .annotate(total=Sum("total_amount"))
    }
    names = sorted(set(scheduled) | set(completed) | set(revenue))
    rows = [
        ModuleRow(
            name=name or "",
            completed=completed.get(name, 0),
            scheduled=scheduled.get(name, 0),
            revenue=Decimal(revenue.get(name, ZERO)),
        )
        for name in names
    ]
    rows.sort(key=lambda row: (-row.completed, row.name))
    return rows


def on_time_stats(start: date, end: date) -> OnTimeStats:
    """Completed jobs started within the arrival grace are on time (BR-020)."""
    start_dt, end_dt = report_bounds(start, end)
    grace = BusinessSettings.get_solo().arrival_grace_minutes or 0
    jobs = Job.objects.filter(
        status=Job.Status.COMPLETED,
        completed_at__gte=start_dt,
        completed_at__lt=end_dt,
        scheduled_start__isnull=False,
    ).values_list("scheduled_start", "arrival_at", "started_at")
    on_time = late = unknown = 0
    for scheduled_start, arrival_at, started_at in jobs:
        actual = arrival_at or started_at
        if actual is None:
            unknown += 1
        elif actual <= scheduled_start + timedelta(minutes=grace):
            on_time += 1
        else:
            late += 1
    return OnTimeStats(
        total=on_time + late + unknown,
        on_time=on_time,
        late=late,
        unknown=unknown,
    )


def repeat_customers(*, limit: int = 10) -> list[RepeatCustomerRow]:
    rows = (
        Job.objects.filter(status=Job.Status.COMPLETED, customer__isnull=False)
        .values("customer_id")
        .annotate(total=Count("id"), last_completed=Max("completed_at"))
        .filter(total__gte=2)
        .order_by("-total", "-last_completed")[:limit]
    )
    from apps.customers.models import Customer

    customers = Customer.objects.in_bulk([row["customer_id"] for row in rows])
    result = []
    for row in rows:
        customer = customers.get(row["customer_id"])
        if customer is None:
            continue
        result.append(
            RepeatCustomerRow(
                customer=customer,
                completed_jobs=row["total"],
                last_completed=row["last_completed"],
            )
        )
    return result


def receivables_rows(*, limit: int | None = 20) -> list[ReceivableRow]:
    """Outstanding invoices (never drafts or void) with days past due."""
    today = timezone.localdate()
    queryset = (
        Invoice.objects.filter(status__in=BILLED_STATUSES, balance__gt=0)
        .select_related("customer")
        .order_by("due_date", "issue_date", "id")
    )
    if limit:
        queryset = queryset[:limit]
    rows = []
    for invoice in queryset:
        overdue = (today - invoice.due_date).days if invoice.due_date else 0
        rows.append(ReceivableRow(invoice=invoice, days_overdue=max(overdue, 0)))
    return rows


def operations_snapshot(start: date, end: date) -> OperationsSnapshot:
    start_dt, end_dt = report_bounds(start, end)
    today = timezone.localdate()
    pending = FollowUp.objects.filter(status=FollowUp.Status.PENDING)
    pending_counts = pending.aggregate(
        total=Count("id"),
        overdue=Count("id", filter=Q(due_date__lt=today)),
        due_today=Count("id", filter=Q(due_date=today)),
        warranty=Count("id", filter=Q(follow_up_type=FollowUp.Type.WARRANTY)),
    )
    complaints = Complaint.objects.exclude(status=Complaint.Status.CLOSED)
    feedback = Feedback.objects.filter(created_at__gte=start_dt, created_at__lt=end_dt)
    severity_rows = complaints.values("severity").annotate(total=Count("id")).order_by("-total")
    severity_labels = dict(Complaint.Severity.choices)
    feedback_counts = feedback.aggregate(average=Avg("rating"), total=Count("id"))
    return OperationsSnapshot(
        pending_follow_ups=pending_counts["total"],
        overdue_follow_ups=pending_counts["overdue"],
        due_today=pending_counts["due_today"],
        warranty_pending=pending_counts["warranty"],
        open_complaints=sum(row["total"] for row in severity_rows),
        complaints_by_severity=[
            (str(severity_labels.get(row["severity"], row["severity"])), row["total"])
            for row in severity_rows
        ],
        feedback_average=feedback_counts["average"],
        feedback_count=feedback_counts["total"],
    )


def _month_start(value: date | datetime) -> date:
    """Normalise a ``TruncMonth`` value; date fields return ``date`` already."""
    return value.date() if isinstance(value, datetime) else value


def revenue_trend(*, months: int = 6, end: date | None = None) -> list[MonthPoint]:
    """Invoiced revenue and completed jobs for the last ``months`` months."""
    end = end or timezone.localdate()
    first = end.replace(day=1)
    for _ in range(months - 1):
        first = (first - timedelta(days=1)).replace(day=1)

    start_dt, end_dt = report_bounds(first, end)
    revenue_rows = (
        Invoice.objects.filter(status__in=BILLED_STATUSES, issue_date__range=(first, end))
        .annotate(month=TruncMonth("issue_date"))
        .values("month")
        .annotate(total=Sum("total_amount"))
    )
    job_rows = (
        Job.objects.filter(
            status=Job.Status.COMPLETED,
            completed_at__gte=start_dt,
            completed_at__lt=end_dt,
        )
        .annotate(month=TruncMonth("completed_at"))
        .values("month")
        .annotate(total=Count("id"))
    )
    revenue = {_month_start(row["month"]): Decimal(row["total"] or ZERO) for row in revenue_rows}
    jobs = {_month_start(row["month"]): row["total"] for row in job_rows}

    points = []
    cursor = first
    while cursor <= end:
        points.append(
            MonthPoint(
                month=cursor,
                revenue=revenue.get(cursor, ZERO),
                completed_jobs=jobs.get(cursor, 0),
            )
        )
        if cursor.month == 12:
            cursor = cursor.replace(year=cursor.year + 1, month=1)
        else:
            cursor = cursor.replace(month=cursor.month + 1)
    return points


def report_data(start: date, end: date) -> dict:
    """Everything the overview page needs, computed once per request."""
    return {
        "summary": period_summary(start, end),
        "modules": module_breakdown(start, end),
        "on_time": on_time_stats(start, end),
        "repeat": repeat_customers(),
        "receivables": receivables_rows(),
        "operations": operations_snapshot(start, end),
        "breakdown": expense_breakdown(start, end),
        "trend": revenue_trend(end=end),
    }
