from __future__ import annotations

from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.htmx import is_htmx
from apps.core.models import AuditLog
from apps.core.permissions import owner_required
from apps.core.services.audit import record_audit, snapshot
from apps.finance.forms import (
    ExpenseCategoryForm,
    ExpenseFilterForm,
    ExpenseForm,
    InvoiceEditForm,
    InvoiceFilterForm,
    InvoiceLineFormSet,
    PaymentForm,
    QuotationForm,
    QuotationLineFormSet,
    SummaryPeriodForm,
    VoidInvoiceForm,
)
from apps.finance.models import Expense, ExpenseCategory, Invoice, Quotation
from apps.finance.money import money
from apps.finance.services.exceptions import FinanceError
from apps.finance.services.expenses import (
    create_expense,
    parts_expense_conflict,
    update_expense,
)
from apps.finance.services.invoices import (
    generate_draft_invoice,
    issue_invoice,
    record_payment,
    record_refund,
    update_draft_invoice,
    void_invoice,
)
from apps.finance.services.quotations import (
    can_edit,
    create_quotation,
    set_status,
    update_quotation,
)
from apps.finance.services.reports import expense_breakdown, invoice_period_jobs, period_summary


def _line_rows(formset):
    rows = []
    for form in formset.forms:
        if not hasattr(form, "cleaned_data"):
            continue
        data = form.cleaned_data
        if not data or data.get("DELETE"):
            continue
        if not data.get("description"):
            continue
        rows.append(
            {
                "description": data["description"],
                "quantity": data["quantity"],
                "unit_price": data["unit_price"],
            }
        )
    return rows


def _rows_subtotal(rows):
    from apps.finance.money import money

    return money(sum((row["quantity"] * row["unit_price"] for row in rows), 0))


@owner_required
@require_GET
def quotation_list(request):
    quotations = Quotation.objects.select_related("customer", "job")
    status = request.GET.get("status", "")
    if status == "past_valid":
        quotations = quotations.filter(
            status__in=[Quotation.Status.DRAFT, Quotation.Status.SENT],
            valid_until__lt=timezone.localdate(),
        )
    elif status in Quotation.Status.values:
        quotations = quotations.filter(status=status)
    customer_id = request.GET.get("customer", "").strip()
    if customer_id.isdigit():
        quotations = quotations.filter(customer_id=customer_id)
    query = request.GET.get("q", "").strip()
    if query:
        quotations = quotations.filter(
            Q(number__icontains=query)
            | Q(customer__name__icontains=query)
            | Q(customer__phone__icontains=query)
        )
    paginator = Paginator(quotations, 25)
    page = paginator.get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    context = {
        "page_obj": page,
        "total": paginator.count,
        "statuses": [*Quotation.Status.choices, ("past_valid", _("Past valid date"))],
        "current_status": status,
        "query": query,
        "querystring": params.urlencode(),
    }
    if is_htmx(request):
        context["oob_counts"] = True
        return render(request, "finance/_quotation_results.html", context)
    return render(request, "finance/quotation_list.html", context)


@owner_required
@require_http_methods(["GET", "POST"])
def quotation_create(request):
    initial = {}
    customer_id = request.GET.get("customer", "").strip()
    if customer_id.isdigit():
        initial["customer"] = customer_id
    form = QuotationForm(request.POST or None, initial=initial, lock_customer=False)
    formset = QuotationLineFormSet(request.POST or None, instance=Quotation())
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        rows = _line_rows(formset)
        discount = form.cleaned_data.get("discount_amount") or 0
        if discount > _rows_subtotal(rows):
            form.add_error("discount_amount", _("Discount cannot be greater than the subtotal."))
        else:
            quotation = create_quotation(
                customer=form.cleaned_data["customer"],
                issue_date=form.cleaned_data.get("issue_date"),
                valid_until=form.cleaned_data.get("valid_until"),
                job=form.cleaned_data.get("job"),
                notes=form.cleaned_data.get("notes", ""),
                terms=form.cleaned_data.get("terms", ""),
                discount_amount=discount,
                lines=rows,
                actor=request.user,
                request=request,
            )
            messages.success(request, _("Quotation created."))
            return redirect("finance:quotation_detail", pk=quotation.pk)
    return render(
        request,
        "finance/quotation_form.html",
        {
            "form": form,
            "formset": formset,
            "title": _("New quotation"),
            "is_edit": False,
        },
    )


@owner_required
@require_GET
def quotation_detail(request, pk: int):
    quotation = get_object_or_404(
        Quotation.objects.select_related("customer", "job", "created_by"), pk=pk
    )
    lines = quotation.lines.all()
    return render(
        request,
        "finance/quotation_detail.html",
        {
            "quotation": quotation,
            "lines": lines,
            "editable": can_edit(quotation),
            "can_create_job": (
                quotation.status == Quotation.Status.ACCEPTED and not quotation.job_id
            ),
            "past_valid": quotation.is_expired(),
            "status_choices": Quotation.Status.choices,
        },
    )


@owner_required
@require_http_methods(["GET", "POST"])
def quotation_edit(request, pk: int):
    quotation = get_object_or_404(Quotation, pk=pk)
    if not can_edit(quotation):
        messages.error(request, _("Only draft or sent quotations can be edited."))
        return redirect("finance:quotation_detail", pk=quotation.pk)
    form = QuotationForm(request.POST or None, instance=quotation, lock_customer=True)
    formset = QuotationLineFormSet(
        request.POST or None, instance=quotation, queryset=quotation.lines.all()
    )
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        rows = _line_rows(formset)
        discount = form.cleaned_data.get("discount_amount") or 0
        if discount > _rows_subtotal(rows):
            form.add_error("discount_amount", _("Discount cannot be greater than the subtotal."))
        else:
            update_quotation(
                quotation,
                issue_date=form.cleaned_data["issue_date"],
                valid_until=form.cleaned_data.get("valid_until"),
                job=form.cleaned_data.get("job"),
                notes=form.cleaned_data.get("notes", ""),
                terms=form.cleaned_data.get("terms", ""),
                discount_amount=discount,
                lines=rows,
                actor=request.user,
                request=request,
            )
            messages.success(request, _("Quotation updated."))
            return redirect("finance:quotation_detail", pk=quotation.pk)
    return render(
        request,
        "finance/quotation_form.html",
        {
            "form": form,
            "formset": formset,
            "title": _("Edit quotation"),
            "quotation": quotation,
            "is_edit": True,
        },
    )


@owner_required
@require_POST
def quotation_status(request, pk: int, status: str):
    quotation = get_object_or_404(Quotation, pk=pk)
    try:
        set_status(quotation, status, actor=request.user, request=request)
    except FinanceError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Quotation status updated."))
    return redirect("finance:quotation_detail", pk=quotation.pk)


def _invoice_context(invoice, **extra):
    invoice.refresh_from_db()
    lines = invoice.lines.select_related("job_part").all()
    payments = invoice.payments.select_related("received_by", "recorded_by").order_by(
        "paid_at", "id"
    )
    context = {
        "invoice": invoice,
        "lines": lines,
        "payments": payments,
        "can_edit": invoice.is_editable(),
        "can_issue": invoice.is_editable(),
        "can_pay": invoice.status
        in {
            Invoice.Status.ISSUED,
            Invoice.Status.PARTIALLY_PAID,
            Invoice.Status.PAID,
        }
        and invoice.balance > 0,
        "can_refund": invoice.status
        in {
            Invoice.Status.ISSUED,
            Invoice.Status.PARTIALLY_PAID,
            Invoice.Status.PAID,
        }
        and invoice.amount_paid > 0,
        "can_void": invoice.status
        in {
            Invoice.Status.ISSUED,
            Invoice.Status.PARTIALLY_PAID,
            Invoice.Status.PAID,
        }
        and invoice.amount_paid == 0,
        "payment_form": PaymentForm(initial={"amount": invoice.balance}),
        "void_form": VoidInvoiceForm(),
    }
    context.update(extra)
    return context


@owner_required
@require_GET
def invoice_list(request):
    form = InvoiceFilterForm(request.GET or None)
    invoices = Invoice.objects.select_related("customer", "job")
    if form.is_valid():
        query = form.cleaned_data.get("q")
        status = form.cleaned_data.get("status")
        if query:
            invoices = invoices.filter(
                Q(number__icontains=query)
                | Q(customer__name__icontains=query)
                | Q(customer__phone__icontains=query)
                | Q(job__job_number__icontains=query)
            )
        if status == "overdue":
            invoices = invoices.filter(
                status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID],
                balance__gt=0,
                due_date__lt=timezone.localdate(),
            )
        elif status:
            invoices = invoices.filter(status=status)
    paginator = Paginator(invoices, 25)
    page = paginator.get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    context = {
        "form": form,
        "page_obj": page,
        "total": paginator.count,
        "querystring": params.urlencode(),
    }
    if is_htmx(request):
        context["oob_counts"] = True
        return render(request, "finance/_invoice_results.html", context)
    return render(request, "finance/invoice_list.html", context)


@owner_required
@require_GET
def invoice_detail(request, pk: int):
    invoice = get_object_or_404(
        Invoice.objects.select_related("customer", "job", "quotation", "created_by"),
        pk=pk,
    )
    return render(request, "finance/invoice_detail.html", _invoice_context(invoice))


@owner_required
@require_http_methods(["GET", "POST"])
def invoice_edit(request, pk: int):
    invoice = get_object_or_404(Invoice, pk=pk)
    if not invoice.is_editable():
        messages.error(request, _("Only a draft invoice can be edited."))
        return redirect("finance:invoice_detail", pk=invoice.pk)
    form = InvoiceEditForm(request.POST or None, instance=invoice)
    formset = InvoiceLineFormSet(
        request.POST or None, instance=invoice, queryset=invoice.lines.all()
    )
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        rows = []
        for line_form in formset.forms:
            data = getattr(line_form, "cleaned_data", None)
            if not data or data.get("DELETE"):
                continue
            if not data.get("description"):
                continue
            rows.append(
                {
                    "kind": data["kind"],
                    "description": data["description"],
                    "quantity": data["quantity"],
                    "unit_price": data["unit_price"],
                }
            )
        discount = form.cleaned_data.get("discount_amount") or 0
        subtotal = _rows_subtotal(rows)
        if discount > subtotal:
            form.add_error("discount_amount", _("Discount cannot be greater than the subtotal."))
        else:
            update_draft_invoice(
                invoice,
                lines=rows,
                discount_amount=discount,
                notes=form.cleaned_data.get("notes", ""),
                terms=form.cleaned_data.get("terms", ""),
                actor=request.user,
                request=request,
            )
            messages.success(request, _("Invoice updated."))
            return redirect("finance:invoice_detail", pk=invoice.pk)
    return render(
        request,
        "finance/invoice_form.html",
        {"invoice": invoice, "form": form, "formset": formset},
    )


@owner_required
@require_POST
def invoice_issue(request, pk: int):
    invoice = get_object_or_404(Invoice, pk=pk)
    try:
        issue_invoice(invoice, actor=request.user, request=request)
    except FinanceError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Invoice issued."))
    return redirect("finance:invoice_detail", pk=invoice.pk)


@owner_required
@require_POST
def invoice_void(request, pk: int):
    invoice = get_object_or_404(Invoice, pk=pk)
    form = VoidInvoiceForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Enter a void reason."))
        return redirect("finance:invoice_detail", pk=invoice.pk)
    try:
        void_invoice(
            invoice, reason=form.cleaned_data["reason"], actor=request.user, request=request
        )
    except FinanceError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Invoice voided."))
    return redirect("finance:invoice_detail", pk=invoice.pk)


@owner_required
@require_http_methods(["GET", "POST"])
def payment_create(request, pk: int):
    invoice = get_object_or_404(Invoice, pk=pk)
    form = PaymentForm(request.POST or None, initial={"amount": invoice.balance, "method": "cash"})
    if request.method == "POST" and form.is_valid():
        try:
            record_payment(
                invoice,
                amount=form.cleaned_data["amount"],
                method=form.cleaned_data["method"],
                reference=form.cleaned_data.get("reference", ""),
                paid_at=form.cleaned_data.get("paid_at"),
                received_by=form.cleaned_data.get("received_by"),
                notes=form.cleaned_data.get("notes", ""),
                actor=request.user,
                request=request,
            )
        except FinanceError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Payment recorded."))
            return redirect("finance:invoice_detail", pk=invoice.pk)
    return render(
        request,
        "finance/payment_form.html",
        {"invoice": invoice, "form": form, "is_refund": False},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def refund_create(request, pk: int):
    invoice = get_object_or_404(Invoice, pk=pk)
    form = PaymentForm(request.POST or None, initial={"method": "cash"})
    if request.method == "POST" and form.is_valid():
        try:
            record_refund(
                invoice,
                amount=form.cleaned_data["amount"],
                method=form.cleaned_data["method"],
                reference=form.cleaned_data.get("reference", ""),
                paid_at=form.cleaned_data.get("paid_at"),
                received_by=form.cleaned_data.get("received_by"),
                notes=form.cleaned_data.get("notes", ""),
                actor=request.user,
                request=request,
            )
        except FinanceError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Refund recorded."))
            return redirect("finance:invoice_detail", pk=invoice.pk)
    return render(
        request,
        "finance/payment_form.html",
        {"invoice": invoice, "form": form, "is_refund": True},
    )


@owner_required
@require_POST
def job_invoice_generate(request, job_pk: int):
    from apps.jobs.models import Job

    job = get_object_or_404(Job, pk=job_pk)
    if job.status != Job.Status.COMPLETED:
        messages.error(request, _("Complete the job before generating an invoice."))
        return redirect("jobs:detail", pk=job.pk)
    invoice = generate_draft_invoice(job, actor=request.user, request=request)
    messages.success(request, _("Invoice draft ready."))
    return redirect("finance:invoice_detail", pk=invoice.pk)


def _expense_queryset(request):
    form = ExpenseFilterForm(request.GET or None)
    expenses = Expense.objects.select_related("category", "job", "employee", "recorded_by")
    if form.is_valid():
        query = form.cleaned_data.get("q")
        category = form.cleaned_data.get("category")
        scope = form.cleaned_data.get("scope")
        date_from = form.cleaned_data.get("date_from")
        date_to = form.cleaned_data.get("date_to")
        if query:
            expenses = expenses.filter(
                Q(description__icontains=query)
                | Q(paid_to__icontains=query)
                | Q(job__job_number__icontains=query)
                | Q(category__name__icontains=query)
            )
        if category:
            expenses = expenses.filter(category=category)
        if scope == "direct":
            expenses = expenses.filter(job__isnull=False)
        elif scope == "operating":
            expenses = expenses.filter(job__isnull=True)
        if date_from:
            expenses = expenses.filter(expense_date__gte=date_from)
        if date_to:
            expenses = expenses.filter(expense_date__lte=date_to)
    return form, expenses.order_by("-expense_date", "-id")


@owner_required
@require_GET
def expense_list(request):
    form, expenses = _expense_queryset(request)
    direct_total = money(
        expenses.filter(job__isnull=False).aggregate(total=Sum("amount"))["total"] or 0
    )
    operating_total = money(
        expenses.filter(job__isnull=True).aggregate(total=Sum("amount"))["total"] or 0
    )
    paginator = Paginator(expenses, 25)
    page = paginator.get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    context = {
        "form": form,
        "page_obj": page,
        "total": paginator.count,
        "direct_total": direct_total,
        "operating_total": operating_total,
        "grand_total": money(direct_total + operating_total),
        "querystring": query.urlencode(),
    }
    if is_htmx(request):
        context["oob_counts"] = True
        return render(request, "finance/_expense_results.html", context)
    return render(request, "finance/expense_list.html", context)


def _expense_form_data(form):
    return {
        "expense_date": form.cleaned_data["expense_date"],
        "category": form.cleaned_data["category"],
        "amount": form.cleaned_data["amount"],
        "paid_to": form.cleaned_data.get("paid_to", ""),
        "method": form.cleaned_data.get("method", "cash"),
        "description": form.cleaned_data.get("description", ""),
        "job": form.cleaned_data.get("job"),
        "employee": form.cleaned_data.get("employee"),
        "equipment": form.cleaned_data.get("equipment"),
    }


def _warn_parts_duplicate(request, expense):
    if parts_expense_conflict(expense.job, expense.category):
        messages.warning(
            request,
            _(
                "This job already records business-purchased parts. "
                "Do not count the same purchase twice as a parts expense."
            ),
        )


@owner_required
@require_http_methods(["GET", "POST"])
def expense_create(request):
    form = ExpenseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            expense = create_expense(
                **_expense_form_data(form), actor=request.user, request=request
            )
        except FinanceError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Expense recorded."))
            _warn_parts_duplicate(request, expense)
            return redirect("finance:expense_list")
    return render(
        request,
        "finance/expense_form.html",
        {"form": form, "title": _("New expense"), "is_edit": False},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def expense_edit(request, pk: int):
    expense = get_object_or_404(Expense, pk=pk)
    form = ExpenseForm(request.POST or None, instance=expense)
    if request.method == "POST" and form.is_valid():
        try:
            expense = update_expense(
                expense, **_expense_form_data(form), actor=request.user, request=request
            )
        except FinanceError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Expense updated."))
            _warn_parts_duplicate(request, expense)
            return redirect("finance:expense_list")
    return render(
        request,
        "finance/expense_form.html",
        {"form": form, "expense": expense, "title": _("Edit expense"), "is_edit": True},
    )


@owner_required
@require_GET
def expense_category_list(request):
    categories = ExpenseCategory.objects.all()
    return render(
        request,
        "finance/expense_category_list.html",
        {"categories": categories},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def expense_category_create(request):
    form = ExpenseCategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        category = form.save()
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="finance.ExpenseCategory",
            entity_id=category.pk,
            actor=request.user,
            after=snapshot(category, ["name", "is_active", "sort_order"]),
            request=request,
        )
        messages.success(request, _("Expense category created."))
        return redirect("finance:expense_category_list")
    return render(
        request,
        "finance/expense_category_form.html",
        {"form": form, "title": _("New expense category"), "is_edit": False},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def expense_category_edit(request, pk: int):
    category = get_object_or_404(ExpenseCategory, pk=pk)
    form = ExpenseCategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        before = snapshot(category, ["name", "is_active", "sort_order"])
        category = form.save()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="finance.ExpenseCategory",
            entity_id=category.pk,
            actor=request.user,
            before=before,
            after=snapshot(category, ["name", "is_active", "sort_order"]),
            request=request,
        )
        messages.success(request, _("Expense category updated."))
        return redirect("finance:expense_category_list")
    return render(
        request,
        "finance/expense_category_form.html",
        {"form": form, "category": category, "title": _("Edit expense category"), "is_edit": True},
    )


def _month_start(day):
    return day.replace(day=1)


def _previous_month_start(day):
    first = _month_start(day)
    if first.month == 1:
        return first.replace(year=first.year - 1, month=12)
    return first.replace(month=first.month - 1)


def _previous_month_end(day):
    return _month_start(day) - timedelta(days=1)


@owner_required
@require_GET
def financial_summary(request):
    today = timezone.localdate()
    period = request.GET.get("period", "this_month")
    form = SummaryPeriodForm(request.GET or None)
    start = form.cleaned_data.get("start") if form.is_valid() else None
    end = form.cleaned_data.get("end") if form.is_valid() else None
    if start is None or end is None:
        if period == "last_month":
            start = _previous_month_start(today)
            end = _previous_month_end(today)
        elif period == "this_year":
            start = today.replace(month=1, day=1)
            end = today
        elif period == "last_30_days":
            start = today - timedelta(days=29)
            end = today
        else:
            period = "this_month"
            start = _month_start(today)
            end = today
    else:
        period = "custom"

    summary = period_summary(start, end)
    return render(
        request,
        "finance/summary.html",
        {
            "form": form,
            "period": period,
            "summary": summary,
            "breakdown": expense_breakdown(start, end),
            "job_profits": invoice_period_jobs(start, end, limit=10),
        },
    )
