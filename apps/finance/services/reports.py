"""Financial summaries and profit (FINANCE.md §1, §7, DATABASE.md §8).

Basis (FINANCE.md §7.1):

- invoiced revenue = invoices issued in the period, void excluded
- refunds/cash = payment rows by transaction date
- direct job costs = business-purchased parts + job-linked expenses, grouped
  with the job's invoice period so job profitability stays consistent
- operating expenses = expenses with no job, by expense date
- receivables = current balances (not historical snapshots)
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from apps.finance.models import Expense, ExpenseCategory, Invoice, Payment
from apps.finance.money import money
from apps.jobs.models import JobPart

BILLED_STATUSES = (
    Invoice.Status.ISSUED,
    Invoice.Status.PARTIALLY_PAID,
    Invoice.Status.PAID,
)

ZERO = Decimal("0")


@dataclass(frozen=True)
class PeriodSummary:
    start: date
    end: date
    invoiced_revenue: Decimal
    invoice_count: int
    refunds: Decimal
    net_revenue: Decimal
    payments_received: Decimal
    cash_collected: Decimal
    direct_parts_cost: Decimal
    direct_job_expenses: Decimal
    direct_costs: Decimal
    operating_expenses: Decimal
    gross_profit: Decimal
    net_profit: Decimal
    receivables: Decimal


@dataclass(frozen=True)
class JobProfit:
    job: object
    invoice: Invoice
    revenue: Decimal
    refunds: Decimal
    net_revenue: Decimal
    parts_cost: Decimal
    expense_cost: Decimal
    direct_cost: Decimal
    gross_profit: Decimal


@dataclass(frozen=True)
class CategoryTotal:
    category: ExpenseCategory
    direct: Decimal
    operating: Decimal
    total: Decimal


def _period_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    if end < start:
        raise ValueError("Period end cannot be before the period start.")
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(start, time.min), tz),
        timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), tz),
    )


def part_unit_cost(part: JobPart) -> Decimal:
    """Actual price when recorded, else the estimate (FINANCE.md §2.2)."""
    if part.actual_unit_price is not None:
        return part.actual_unit_price
    if part.estimated_unit_price is not None:
        return part.estimated_unit_price
    return ZERO


def _parts_cost(parts) -> Decimal:
    """Sum business-purchased parts, rounding each line before adding (FINANCE §2.2)."""
    return money(sum((money(part_unit_cost(part) * part.quantity) for part in parts), ZERO))


def job_direct_parts_cost(job) -> Decimal:
    return _parts_cost(job.parts.filter(purchaser=JobPart.Purchaser.BUSINESS))


def job_direct_expenses(job) -> Decimal:
    total = job.expenses.aggregate(total=Sum("amount"))["total"] or ZERO
    return money(total)


def job_direct_cost(job) -> Decimal:
    return money(job_direct_parts_cost(job) + job_direct_expenses(job))


def job_profit(job, *, invoice: Invoice | None = None) -> JobProfit | None:
    """Profit for one job; None until its invoice is issued (drafts are not revenue).

    Pass ``invoice`` when the caller already fetched it to avoid a duplicate
    query (used by :func:`invoice_period_jobs`).
    """
    if invoice is None:
        invoice = (
            Invoice.objects.filter(job=job, status__in=BILLED_STATUSES)
            .select_related("job", "customer")
            .first()
        )
    if invoice is None:
        return None
    refunds = (
        invoice.payments.filter(payment_type=Payment.Type.REFUND).aggregate(total=Sum("amount"))[
            "total"
        ]
        or ZERO
    )
    refunds = money(refunds)
    revenue = money(invoice.total_amount)
    net_revenue = money(revenue - refunds)
    parts_cost = job_direct_parts_cost(job)
    expense_cost = job_direct_expenses(job)
    direct_cost = money(parts_cost + expense_cost)
    return JobProfit(
        job=job,
        invoice=invoice,
        revenue=revenue,
        refunds=refunds,
        net_revenue=net_revenue,
        parts_cost=parts_cost,
        expense_cost=expense_cost,
        direct_cost=direct_cost,
        gross_profit=money(net_revenue - direct_cost),
    )


def receivables() -> Decimal:
    total = (
        Invoice.objects.filter(status__in=BILLED_STATUSES).aggregate(total=Sum("balance"))["total"]
        or ZERO
    )
    return money(total)


def _invoiced_jobs(start: date, end: date):
    return list(
        Invoice.objects.filter(status__in=BILLED_STATUSES, issue_date__range=(start, end))
        .select_related("job")
        .values_list("job_id", flat=True)
    )


def period_summary(start: date, end: date) -> PeriodSummary:
    _period_bounds(start, end)  # validate bounds
    invoices = Invoice.objects.filter(status__in=BILLED_STATUSES, issue_date__range=(start, end))
    revenue = money(invoices.aggregate(total=Sum("total_amount"))["total"] or ZERO)
    invoice_count = invoices.count()

    start_dt, end_dt = _period_bounds(start, end)
    payment_rows = Payment.objects.filter(paid_at__gte=start_dt, paid_at__lt=end_dt)
    payments_received = money(
        payment_rows.filter(payment_type=Payment.Type.PAYMENT).aggregate(total=Sum("amount"))[
            "total"
        ]
        or ZERO
    )
    refunds = money(
        payment_rows.filter(payment_type=Payment.Type.REFUND).aggregate(total=Sum("amount"))[
            "total"
        ]
        or ZERO
    )

    job_ids = [job_id for job_id in _invoiced_jobs(start, end) if job_id]
    parts = JobPart.objects.filter(job_id__in=job_ids, purchaser=JobPart.Purchaser.BUSINESS)
    direct_parts_cost = money(
        sum((money(part_unit_cost(part) * part.quantity) for part in parts), ZERO)
    )
    direct_job_expenses = money(
        Expense.objects.filter(job_id__in=job_ids).aggregate(total=Sum("amount"))["total"] or ZERO
    )
    operating_expenses = money(
        Expense.objects.filter(job__isnull=True, expense_date__range=(start, end)).aggregate(
            total=Sum("amount")
        )["total"]
        or ZERO
    )

    direct_costs = money(direct_parts_cost + direct_job_expenses)
    net_revenue = money(revenue - refunds)
    gross_profit = money(net_revenue - direct_costs)
    net_profit = money(gross_profit - operating_expenses)

    return PeriodSummary(
        start=start,
        end=end,
        invoiced_revenue=revenue,
        invoice_count=invoice_count,
        refunds=refunds,
        net_revenue=net_revenue,
        payments_received=payments_received,
        cash_collected=money(payments_received - refunds),
        direct_parts_cost=direct_parts_cost,
        direct_job_expenses=direct_job_expenses,
        direct_costs=direct_costs,
        operating_expenses=operating_expenses,
        gross_profit=gross_profit,
        net_profit=net_profit,
        receivables=receivables(),
    )


def expense_breakdown(start: date, end: date) -> list[CategoryTotal]:
    """Expenses by category; job-linked rows follow the invoice period (FINANCE.md §7.1)."""
    job_ids = [job_id for job_id in _invoiced_jobs(start, end) if job_id]
    direct_rows = (
        Expense.objects.filter(job_id__in=job_ids)
        .values("category_id")
        .annotate(total=Sum("amount"))
    )
    operating_rows = (
        Expense.objects.filter(job__isnull=True, expense_date__range=(start, end))
        .values("category_id")
        .annotate(total=Sum("amount"))
    )

    totals: dict[int, dict[str, Decimal]] = {}
    for row in direct_rows:
        bucket = totals.setdefault(row["category_id"], {"direct": ZERO, "operating": ZERO})
        bucket["direct"] = money(row["total"] or ZERO)
    for row in operating_rows:
        bucket = totals.setdefault(row["category_id"], {"direct": ZERO, "operating": ZERO})
        bucket["operating"] = money(row["total"] or ZERO)
    if not totals:
        return []

    categories = ExpenseCategory.objects.in_bulk(totals.keys())
    result = []
    for category_id, bucket in totals.items():
        category = categories.get(category_id)
        if category is None:
            continue
        result.append(
            CategoryTotal(
                category=category,
                direct=bucket["direct"],
                operating=bucket["operating"],
                total=money(bucket["direct"] + bucket["operating"]),
            )
        )
    result.sort(key=lambda item: (-item.total, item.category.name))
    return result


def invoice_period_jobs(start: date, end: date, *, limit: int = 10) -> list[JobProfit]:
    """Job profit rows for jobs invoiced in the period, newest first.

    Costs and refunds are fetched in bulk so the summary page stays a fixed
    number of queries instead of one round-trip per invoice.
    """
    invoices = list(
        Invoice.objects.filter(status__in=BILLED_STATUSES, issue_date__range=(start, end))
        .select_related("job", "customer")
        .order_by("-issue_date", "-id")[:limit]
    )
    invoices = [invoice for invoice in invoices if invoice.job_id]
    if not invoices:
        return []

    job_ids = [invoice.job_id for invoice in invoices]

    refunds = {
        row["invoice_id"]: money(row["total"] or ZERO)
        for row in Payment.objects.filter(
            invoice_id__in=[invoice.pk for invoice in invoices],
            payment_type=Payment.Type.REFUND,
        )
        .values("invoice_id")
        .annotate(total=Sum("amount"))
    }

    parts_by_job: dict[int, list[JobPart]] = defaultdict(list)
    for part in JobPart.objects.filter(
        job_id__in=job_ids, purchaser=JobPart.Purchaser.BUSINESS
    ):
        parts_by_job[part.job_id].append(part)

    expenses_by_job = {
        row["job_id"]: money(row["total"] or ZERO)
        for row in Expense.objects.filter(job_id__in=job_ids)
        .values("job_id")
        .annotate(total=Sum("amount"))
    }

    rows = []
    for invoice in invoices:
        job = invoice.job
        revenue = money(invoice.total_amount)
        refund = refunds.get(invoice.pk, ZERO)
        net_revenue = money(revenue - refund)
        parts_cost = _parts_cost(parts_by_job.get(invoice.job_id, ()))
        expense_cost = expenses_by_job.get(invoice.job_id, ZERO)
        direct_cost = money(parts_cost + expense_cost)
        rows.append(
            JobProfit(
                job=job,
                invoice=invoice,
                revenue=revenue,
                refunds=refund,
                net_revenue=net_revenue,
                parts_cost=parts_cost,
                expense_cost=expense_cost,
                direct_cost=direct_cost,
                gross_profit=money(net_revenue - direct_cost),
            )
        )
    return rows
