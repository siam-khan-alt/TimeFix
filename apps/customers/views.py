from __future__ import annotations

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core import hooks
from apps.core.htmx import is_htmx
from apps.core.models import AuditLog
from apps.core.permissions import owner_required
from apps.core.services.audit import record_audit, snapshot
from apps.customers.forms import (
    CustomerAddressForm,
    CustomerForm,
    CustomerSearchForm,
)
from apps.customers.models import Customer, CustomerAddress


def _duplicates(form: CustomerForm):
    phone = form.cleaned_data.get("phone") if form.is_valid() else None
    name = form.cleaned_data.get("name") if form.is_valid() else None
    if form.is_bound:
        phone = phone or form.data.get("phone", "").strip()
        name = name or form.data.get("name", "").strip()
    exact = Customer.objects.filter(phone=phone) if phone else Customer.objects.none()
    fuzzy = Customer.objects.none()
    if name:
        fuzzy = (
            Customer.objects.filter(Q(name__icontains=name) | Q(alt_phone=phone))
            .exclude(pk__in=exact.values("pk"))
            .order_by("name")[:5]
        )
    return exact, fuzzy


@owner_required
@require_GET
def customer_list(request):
    form = CustomerSearchForm(request.GET or None)
    customers = Customer.objects.prefetch_related("addresses")
    if form.is_valid():
        q = form.cleaned_data.get("q")
        status = form.cleaned_data.get("status")
        if q:
            customers = customers.filter(
                Q(name__icontains=q)
                | Q(phone__icontains=q)
                | Q(alt_phone__icontains=q)
                | Q(addresses__area__icontains=q)
                | Q(addresses__address_line__icontains=q)
            ).distinct()
        if status == "active":
            customers = customers.filter(is_active=True)
        elif status == "archived":
            customers = customers.filter(is_active=False)
    paginator = Paginator(customers.order_by("name"), 25)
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
        return render(request, "customers/_customer_results.html", context)
    return render(request, "customers/customer_list.html", context)


@owner_required
@require_http_methods(["GET", "POST"])
def customer_create(request):
    form = CustomerForm(data=request.POST or None)
    duplicates: list[Customer] = []
    fuzzy: list[Customer] = []
    if request.method == "POST" and form.is_valid():
        exact, fuzzy_qs = _duplicates(form)
        duplicates = list(exact)
        fuzzy = list(fuzzy_qs)
        if (duplicates or fuzzy) and not form.cleaned_data.get("confirm_duplicate"):
            messages.warning(
                request,
                _("A similar customer may already exist. Review the list before saving."),
            )
        else:
            customer = form.save(commit=False)
            customer.created_by = request.user
            customer.save()
            record_audit(
                action=AuditLog.Action.CREATE,
                entity_type="customers.Customer",
                entity_id=customer.pk,
                actor=request.user,
                after=snapshot(customer, ["code", "name", "phone"]),
                request=request,
            )
            messages.success(request, _("Customer created."))
            return redirect("customers:detail", pk=customer.pk)
    return render(
        request,
        "customers/customer_form.html",
        {
            "form": form,
            "title": _("Add customer"),
            "duplicates": duplicates,
            "fuzzy_duplicates": fuzzy,
        },
    )


@owner_required
@require_GET
def customer_detail(request, pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    addresses = customer.addresses.all()
    return render(
        request,
        "customers/customer_detail.html",
        {
            "customer": customer,
            "addresses": addresses,
            "outstanding": hooks.provide("customer_outstanding", customer=customer),
            "contact_log": hooks.provide("customer_contact_log", customer=customer, limit=5) or [],
            "open_follow_ups": hooks.provide("customer_open_follow_ups", customer=customer, limit=5)
            or [],
            "open_complaints": hooks.provide("customer_open_complaints", customer=customer, limit=5)
            or [],
            "maintenance_plans": hooks.provide(
                "customer_maintenance_plans", customer=customer, limit=5
            )
            or [],
        },
    )


@owner_required
@require_http_methods(["GET", "POST"])
def customer_edit(request, pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    before = snapshot(customer, ["name", "phone", "alt_phone", "email", "notes"])
    form = CustomerForm(instance=customer, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        customer = form.save()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="customers.Customer",
            entity_id=customer.pk,
            actor=request.user,
            before=before,
            after=snapshot(customer, ["name", "phone", "alt_phone", "email", "notes"]),
            request=request,
        )
        messages.success(request, _("Customer updated."))
        return redirect("customers:detail", pk=customer.pk)
    return render(
        request,
        "customers/customer_form.html",
        {"form": form, "title": _("Edit customer"), "customer": customer},
    )


@owner_required
@require_POST
def customer_archive(request, pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    if customer.is_active:
        customer.archive(actor=request.user)
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="customers.Customer",
            entity_id=customer.pk,
            actor=request.user,
            before={"is_active": True},
            after={"is_active": False},
            reason=request.POST.get("reason", "Archived"),
            request=request,
        )
        messages.success(request, _("Customer archived. Existing history remains available."))
    return redirect("customers:detail", pk=customer.pk)


@owner_required
@require_POST
def customer_restore(request, pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    if not customer.is_active:
        customer.restore()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="customers.Customer",
            entity_id=customer.pk,
            actor=request.user,
            before={"is_active": False},
            after={"is_active": True},
            reason=request.POST.get("reason", "Restored"),
            request=request,
        )
        messages.success(request, _("Customer restored."))
    return redirect("customers:detail", pk=customer.pk)


@owner_required
@require_http_methods(["GET", "POST"])
def address_create(request, pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    form = CustomerAddressForm(data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        address = form.save(commit=False)
        address.customer = customer
        address.save()
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="customers.CustomerAddress",
            entity_id=address.pk,
            actor=request.user,
            after=snapshot(address, ["area", "address_line", "is_primary"]),
            request=request,
        )
        messages.success(request, _("Address added."))
        return redirect("customers:detail", pk=customer.pk)
    return render(
        request,
        "customers/address_form.html",
        {"form": form, "customer": customer, "title": _("Add address")},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def address_edit(request, pk: int, address_pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    address = get_object_or_404(CustomerAddress, pk=address_pk, customer=customer)
    form = CustomerAddressForm(instance=address, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        address = form.save()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="customers.CustomerAddress",
            entity_id=address.pk,
            actor=request.user,
            after=snapshot(address, ["area", "address_line", "is_primary", "is_active"]),
            request=request,
        )
        messages.success(request, _("Address updated."))
        return redirect("customers:detail", pk=customer.pk)
    return render(
        request,
        "customers/address_form.html",
        {"form": form, "customer": customer, "title": _("Edit address"), "address": address},
    )
