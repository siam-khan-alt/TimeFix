from __future__ import annotations

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.htmx import is_htmx
from apps.core.permissions import owner_required
from apps.equipment.forms import (
    AssignForm,
    EquipmentFilterForm,
    EquipmentForm,
    MaintenanceForm,
    RetireForm,
)
from apps.equipment.models import Equipment
from apps.equipment.services import (
    EquipmentError,
    assign_equipment,
    create_equipment,
    record_maintenance,
    retire_equipment,
    update_equipment,
)


def _form_payload(form) -> dict:
    data = form.cleaned_data
    return {
        "name": data["name"],
        "category": data["category"],
        "brand": data.get("brand", ""),
        "model": data.get("model", ""),
        "serial_number": data.get("serial_number", ""),
        "purchase_date": data.get("purchase_date"),
        "purchase_price": data.get("purchase_price"),
        "condition": data.get("condition", Equipment.Condition.GOOD),
        "notes": data.get("notes", ""),
    }


@owner_required
@require_GET
def equipment_list(request):
    form = EquipmentFilterForm(request.GET or None)
    items = Equipment.objects.select_related("assigned_employee")
    if form.is_valid():
        query = form.cleaned_data.get("q")
        status = form.cleaned_data.get("status")
        category = form.cleaned_data.get("category")
        if query:
            items = items.filter(
                Q(code__icontains=query)
                | Q(name__icontains=query)
                | Q(brand__icontains=query)
                | Q(model__icontains=query)
                | Q(serial_number__icontains=query)
            )
        if status:
            items = items.filter(status=status)
        if category:
            items = items.filter(category=category)
    paginator = Paginator(items, 25)
    page = paginator.get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    context = {
        "form": form,
        "page_obj": page,
        "total": paginator.count,
        "querystring": query.urlencode(),
    }
    if is_htmx(request):
        context["oob_counts"] = True
        return render(request, "equipment/_equipment_results.html", context)
    return render(request, "equipment/list.html", context)


@owner_required
@require_GET
def equipment_detail(request, pk: int):
    equipment = get_object_or_404(Equipment.objects.select_related("assigned_employee"), pk=pk)
    return render(
        request,
        "equipment/detail.html",
        {
            "equipment": equipment,
            "records": equipment.maintenance_records.select_related("recorded_by"),
            "assign_form": AssignForm(initial={"employee": equipment.assigned_employee}),
            "retire_form": RetireForm(),
            "maintenance_form": MaintenanceForm(),
        },
    )


@owner_required
@require_http_methods(["GET", "POST"])
def equipment_create(request):
    form = EquipmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            equipment = create_equipment(**_form_payload(form), actor=request.user, request=request)
        except EquipmentError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Equipment registered."))
            return redirect("equipment:detail", pk=equipment.pk)
    return render(
        request,
        "equipment/form.html",
        {"form": form, "title": _("New equipment"), "is_edit": False},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def equipment_edit(request, pk: int):
    equipment = get_object_or_404(Equipment, pk=pk)
    form = EquipmentForm(request.POST or None, instance=equipment)
    if request.method == "POST" and form.is_valid():
        try:
            equipment = update_equipment(
                equipment, **_form_payload(form), actor=request.user, request=request
            )
        except EquipmentError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Equipment updated."))
            return redirect("equipment:detail", pk=equipment.pk)
    return render(
        request,
        "equipment/form.html",
        {"form": form, "equipment": equipment, "title": _("Edit equipment"), "is_edit": True},
    )


@owner_required
@require_POST
def equipment_assign(request, pk: int):
    equipment = get_object_or_404(Equipment, pk=pk)
    form = AssignForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Choose an employee or mark the equipment available."))
        return redirect("equipment:detail", pk=equipment.pk)
    try:
        assign_equipment(
            equipment,
            form.cleaned_data.get("employee"),
            actor=request.user,
            request=request,
        )
    except EquipmentError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Equipment assignment updated."))
    return redirect("equipment:detail", pk=equipment.pk)


@owner_required
@require_POST
def equipment_retire(request, pk: int):
    equipment = get_object_or_404(Equipment, pk=pk)
    form = RetireForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Enter a retirement reason."))
        return redirect("equipment:detail", pk=equipment.pk)
    try:
        retire_equipment(
            equipment, reason=form.cleaned_data["reason"], actor=request.user, request=request
        )
    except EquipmentError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Equipment retired. History is preserved."))
    return redirect("equipment:detail", pk=equipment.pk)


@owner_required
@require_http_methods(["GET", "POST"])
def equipment_maintenance_create(request, pk: int):
    equipment = get_object_or_404(Equipment, pk=pk)
    form = MaintenanceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            record_maintenance(
                equipment,
                maintenance_type=form.cleaned_data["maintenance_type"],
                performed_on=form.cleaned_data["performed_on"],
                cost=form.cleaned_data["cost"],
                vendor=form.cleaned_data.get("vendor", ""),
                description=form.cleaned_data.get("description", ""),
                next_due_date=form.cleaned_data.get("next_due_date"),
                actor=request.user,
                request=request,
            )
        except EquipmentError as error:
            form.add_error(None, str(error))
        else:
            messages.success(
                request,
                _("Maintenance recorded. To affect profit, record the cost as an expense too."),
            )
            return redirect("equipment:detail", pk=equipment.pk)
    return render(
        request,
        "equipment/maintenance_form.html",
        {
            "form": form,
            "equipment": equipment,
        },
    )
