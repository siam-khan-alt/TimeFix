"""Owner-only reports and CSV exports (ROADMAP Phase 5)."""

from __future__ import annotations

import csv
from datetime import date, timedelta

from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from apps.core.models import AuditLog
from apps.core.permissions import owner_required
from apps.core.services.audit import record_audit
from apps.finance.forms import SummaryPeriodForm
from apps.finance.models import Expense, Invoice
from apps.jobs.models import Job
from apps.reports.services import receivables_rows, report_bounds, report_data

_CSV_INJECTION_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def resolve_period(request) -> tuple[str, date, date, SummaryPeriodForm]:
    """Same presets as the financial summary so both pages agree."""
    today = timezone.localdate()
    period = request.GET.get("period", "this_month")
    form = SummaryPeriodForm(request.GET or None)
    start = form.cleaned_data.get("start") if form.is_valid() else None
    end = form.cleaned_data.get("end") if form.is_valid() else None
    if start is None or end is None:
        if period == "last_month":
            first = today.replace(day=1)
            end = first - timedelta(days=1)
            start = end.replace(day=1)
        elif period == "this_year":
            start = today.replace(month=1, day=1)
            end = today
        elif period == "last_30_days":
            start = today - timedelta(days=29)
            end = today
        else:
            period = "this_month"
            start = today.replace(day=1)
            end = today
    else:
        period = "custom"
    return period, start, end, form


def _safe_cell(value):
    """Neutralise spreadsheet formula injection without changing real values."""
    if isinstance(value, str) and value[:1] in _CSV_INJECTION_PREFIXES:
        return "'" + value
    return value


def _csv_response(filename: str) -> HttpResponse:
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    response.write("\ufeff")  # Excel reads Bengali text correctly with a BOM.
    return response


def _write_rows(response, header: list[str], rows) -> int:
    writer = csv.writer(response)
    writer.writerow(header)
    count = 0
    for row in rows:
        writer.writerow([_safe_cell(value) for value in row])
        count += 1
    return count


def _audit_export(
    request,
    name: str,
    *,
    rows: int,
    start: date | None = None,
    end: date | None = None,
):
    record_audit(
        action=AuditLog.Action.EXPORT,
        entity_type="report",
        entity_id=name,
        after={
            "rows": rows,
            "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None,
        },
        request=request,
    )


@owner_required
@require_GET
def overview(request):
    period, start, end, form = resolve_period(request)
    data = report_data(start, end)
    data["max_module_completed"] = max((row.completed for row in data["modules"]), default=0)
    data["max_trend_revenue"] = max((point.revenue for point in data["trend"]), default=0)
    return render(
        request,
        "reports/overview.html",
        {
            "period": period,
            "start": start,
            "end": end,
            "form": form,
            "data": data,
            "today": timezone.localdate(),
        },
    )


@owner_required
@require_GET
def export_jobs(request):
    _period, start, end, _form = resolve_period(request)
    start_dt, end_dt = report_bounds(start, end)
    jobs = (
        Job.objects.filter(scheduled_start__gte=start_dt, scheduled_start__lt=end_dt)
        .select_related("customer", "service_module", "assigned_technician")
        .order_by("scheduled_start", "id")
    )
    response = _csv_response(f"timefix-jobs-{start}-{end}.csv")
    rows = _write_rows(
        response,
        [
            _("Job"),
            _("Scheduled"),
            _("Customer"),
            _("Phone"),
            _("Module"),
            _("Status"),
            _("Technician"),
            _("Labor charge"),
            _("Other charge"),
            _("Discount"),
        ],
        (
            (
                job.job_number,
                job.scheduled_start.isoformat() if job.scheduled_start else "",
                job.customer.name,
                job.customer.phone,
                job.service_module.name,
                job.get_status_display(),
                job.assigned_technician.full_name if job.assigned_technician else "",
                job.labor_charge,
                job.other_charge,
                job.discount_amount,
            )
            for job in jobs
        ),
    )
    _audit_export(request, "jobs", rows=rows, start=start, end=end)
    return response


@owner_required
@require_GET
def export_invoices(request):
    _period, start, end, _form = resolve_period(request)
    invoices = (
        Invoice.objects.filter(status__in=("issued", "partially_paid", "paid"))
        .filter(issue_date__range=(start, end))
        .select_related("customer", "job")
        .order_by("issue_date", "id")
    )
    response = _csv_response(f"timefix-invoices-{start}-{end}.csv")
    rows = _write_rows(
        response,
        [
            _("Invoice"),
            _("Issue date"),
            _("Due date"),
            _("Customer"),
            _("Job"),
            _("Status"),
            _("Total"),
            _("Paid"),
            _("Balance"),
        ],
        (
            (
                invoice.number or "",
                invoice.issue_date.isoformat() if invoice.issue_date else "",
                invoice.due_date.isoformat() if invoice.due_date else "",
                invoice.customer.name,
                invoice.job.job_number if invoice.job_id else "",
                invoice.get_status_display(),
                invoice.total_amount,
                invoice.amount_paid,
                invoice.balance,
            )
            for invoice in invoices
        ),
    )
    _audit_export(request, "invoices", rows=rows, start=start, end=end)
    return response


@owner_required
@require_GET
def export_expenses(request):
    _period, start, end, _form = resolve_period(request)
    expenses = (
        Expense.objects.filter(expense_date__range=(start, end))
        .select_related("category", "job", "employee", "equipment")
        .order_by("expense_date", "id")
    )
    response = _csv_response(f"timefix-expenses-{start}-{end}.csv")
    rows = _write_rows(
        response,
        [
            _("Date"),
            _("Category"),
            _("Amount"),
            _("Type"),
            _("Job"),
            _("Paid to"),
            _("Method"),
            _("Description"),
        ],
        (
            (
                expense.expense_date.isoformat(),
                expense.category.name,
                expense.amount,
                _("Direct job cost") if expense.job_id else _("Operating"),
                expense.job.job_number if expense.job_id else "",
                expense.paid_to,
                expense.get_method_display(),
                expense.description,
            )
            for expense in expenses
        ),
    )
    _audit_export(request, "expenses", rows=rows, start=start, end=end)
    return response


@owner_required
@require_GET
def export_receivables(request):
    rows_data = receivables_rows(limit=None)
    response = _csv_response(f"timefix-receivables-{timezone.localdate()}.csv")
    rows = _write_rows(
        response,
        [
            _("Invoice"),
            _("Customer"),
            _("Phone"),
            _("Issue date"),
            _("Due date"),
            _("Total"),
            _("Paid"),
            _("Balance"),
            _("Days overdue"),
        ],
        (
            (
                row.invoice.number or "",
                row.invoice.customer.name,
                row.invoice.customer.phone,
                row.invoice.issue_date.isoformat() if row.invoice.issue_date else "",
                row.invoice.due_date.isoformat() if row.invoice.due_date else "",
                row.invoice.total_amount,
                row.invoice.amount_paid,
                row.invoice.balance,
                row.days_overdue,
            )
            for row in rows_data
        ),
    )
    _audit_export(request, "receivables", rows=rows)
    return response
