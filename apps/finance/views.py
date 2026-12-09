from __future__ import annotations

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.permissions import owner_required
from apps.finance.forms import QuotationForm, QuotationLineFormSet
from apps.finance.models import Quotation
from apps.finance.services.exceptions import FinanceError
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
