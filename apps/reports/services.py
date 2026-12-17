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

from apps.core.models import BusinessSettings, Employee
from apps.finance.models import Invoice
from apps.finance.money import money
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


@dataclass(frozen=True)
class TechnicianRow:
    employee: object | None
    completed: int
    on_time: int
    late: int
    unknown: int
    revenue: Decimal

    @property
    def on_time_rate(self) -> int:
        known = self.on_time + self.late
        if not known:
            return 0
        return round(self.on_time * 100 / known)


@dataclass(frozen=True)
class CallbackStats:
    completed: int
    warranty_visits: int

    @property
    def rate(self) -> int:
        """Warranty return visits as a share of completed jobs (provisional KPI)."""
        if not self.completed:
            return 0
        return round(self.warranty_visits * 100 / self.completed)


@dataclass(frozen=True)
class RepairTimeStats:
    jobs: int
    average_minutes: int


@dataclass(frozen=True)
class AgingBucket:
    key: str
    count: int
    total: Decimal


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


def technician_scorecard(start: date, end: date) -> list[TechnicianRow]:
    """Completed jobs, on-time rate and invoiced revenue per technician."""
    start_dt, end_dt = report_bounds(start, end)
    grace = BusinessSettings.get_solo().arrival_grace_minutes or 0
    completed_jobs = list(
        Job.objects.filter(
            status=Job.Status.COMPLETED,
            completed_at__gte=start_dt,
            completed_at__lt=end_dt,
        ).values_list(
            "assigned_technician_id",
            "scheduled_start",
            "arrival_at",
            "started_at",
        )
    )
    revenue_rows = (
        Invoice.objects.filter(status__in=BILLED_STATUSES, issue_date__range=(start, end))
        .values("job__assigned_technician_id")
        .annotate(total=Sum("total_amount"))
    )
    buckets: dict[int | None, dict[str, int]] = {}
    for technician_id, scheduled_start, arrival_at, started_at in completed_jobs:
        bucket = buckets.setdefault(
            technician_id, {"completed": 0, "on_time": 0, "late": 0, "unknown": 0}
        )
        bucket["completed"] += 1
        actual = arrival_at or started_at
        if scheduled_start is None or actual is None:
            bucket["unknown"] += 1
        elif actual <= scheduled_start + timedelta(minutes=grace):
            bucket["on_time"] += 1
        else:
            bucket["late"] += 1
    revenue = {
        row["job__assigned_technician_id"]: Decimal(row["total"] or ZERO) for row in revenue_rows
    }
    technician_ids = {key for key in buckets if key is not None}
    employees = Employee.objects.in_bulk(technician_ids)
    rows = []
    for technician_id in set(buckets) | set(revenue):
        if technician_id is not None and technician_id not in employees:
            continue
        bucket = buckets.get(technician_id, {"completed": 0, "on_time": 0, "late": 0, "unknown": 0})
        rows.append(
            TechnicianRow(
                employee=employees.get(technician_id),
                completed=bucket["completed"],
                on_time=bucket["on_time"],
                late=bucket["late"],
                unknown=bucket["unknown"],
                revenue=money(revenue.get(technician_id, ZERO)),
            )
        )
    rows.sort(
        key=lambda row: (
            row.employee is None,
            -row.completed,
            -row.revenue,
            row.employee.full_name if row.employee else "",
        )
    )
    return rows


def callback_stats(start: date, end: date) -> CallbackStats:
    """Warranty return visits among jobs completed in the period."""
    start_dt, end_dt = report_bounds(start, end)
    counts = Job.objects.filter(
        status=Job.Status.COMPLETED,
        completed_at__gte=start_dt,
        completed_at__lt=end_dt,
    ).aggregate(total=Count("id"), warranty=Count("id", filter=Q(is_warranty=True)))
    return CallbackStats(completed=counts["total"], warranty_visits=counts["warranty"])


def repair_time_stats(start: date, end: date) -> RepairTimeStats:
    """Average minutes between start and completion for timed completed jobs."""
    start_dt, end_dt = report_bounds(start, end)
    rows = Job.objects.filter(
        status=Job.Status.COMPLETED,
        completed_at__gte=start_dt,
        completed_at__lt=end_dt,
        started_at__isnull=False,
    ).values_list("started_at", "completed_at")
    total_minutes = 0.0
    count = 0
    for started_at, completed_at in rows:
        if completed_at is None or completed_at < started_at:
            continue
        total_minutes += (completed_at - started_at).total_seconds() / 60
        count += 1
    average = round(total_minutes / count) if count else 0
    return RepairTimeStats(jobs=count, average_minutes=average)


def receivable_aging() -> list[AgingBucket]:
    """Current open balances split by days past due."""
    today = timezone.localdate()
    totals = {
        "current": {"count": 0, "total": ZERO},
        "1_30": {"count": 0, "total": ZERO},
        "31_60": {"count": 0, "total": ZERO},
        "61_plus": {"count": 0, "total": ZERO},
    }
    rows = Invoice.objects.filter(status__in=BILLED_STATUSES, balance__gt=0).values_list(
        "due_date", "balance"
    )
    for due_date, balance in rows:
        days_overdue = (today - due_date).days if due_date else 0
        if days_overdue <= 0:
            key = "current"
        elif days_overdue <= 30:
            key = "1_30"
        elif days_overdue <= 60:
            key = "31_60"
        else:
            key = "61_plus"
        totals[key]["count"] += 1
        totals[key]["total"] += balance
    return [
        AgingBucket(key=key, count=bucket["count"], total=money(bucket["total"]))
        for key, bucket in totals.items()
    ]


def warranties_expiring(*, days: int = 30, limit: int = 10) -> list[Job]:
    """Jobs whose warranty ends in the next ``days`` days."""
    today = timezone.localdate()
    return list(
        Job.objects.filter(
            warranty_ends_on__gte=today,
            warranty_ends_on__lte=today + timedelta(days=days),
        )
        .exclude(status__in=[Job.Status.CANCELLED, Job.Status.NO_SHOW])
        .select_related("customer")
        .order_by("warranty_ends_on", "id")[:limit]
    )


def equipment_maintenance_due(*, days: int = 30, limit: int = 10):
    """Equipment service due soon or overdue, from the latest maintenance row."""
    from apps.equipment.services import maintenance_due

    return maintenance_due(days=days, limit=limit)


def maintenance_plans_due(*, days: int = 30, limit: int = 10):
    """Customer maintenance plans with a visit or renewal within ``days``."""
    from apps.maintenance.services import upcoming_plans

    return upcoming_plans(days=days, limit=limit)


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
        "technicians": technician_scorecard(start, end),
        "callbacks": callback_stats(start, end),
        "repair_time": repair_time_stats(start, end),
        "aging": receivable_aging(),
        "warranties_expiring": warranties_expiring(),
        "equipment_due": equipment_maintenance_due(),
        "maintenance_plans_due": maintenance_plans_due(),
    }
