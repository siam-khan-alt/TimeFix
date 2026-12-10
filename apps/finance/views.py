from __future__ import annotations

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.permissions import owner_required
from apps.finance.forms import (
    InvoiceEditForm,
    InvoiceFilterForm,
    InvoiceLineFormSet,
    PaymentForm,
    QuotationForm,
    QuotationLineFormSet,
    VoidInvoiceForm,
)
from apps.finance.models import Invoice, Quotation
from apps.finance.services.exceptions import FinanceError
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
    if status in Quotation.Status.values:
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
    return render(
        request,
        "finance/quotation_list.html",
        {
            "page_obj": page,
            "total": paginator.count,
            "statuses": Quotation.Status.choices,
            "current_status": status,
            "query": query,
        },
    )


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
        if status:
            invoices = invoices.filter(status=status)
    paginator = Paginator(invoices, 25)
    page = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "finance/invoice_list.html",
        {"form": form, "page_obj": page, "total": paginator.count},
    )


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
