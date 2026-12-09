from __future__ import annotations

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_http_methods, require_POST

from apps.catalog.forms import CatalogItemForm
from apps.catalog.models import ServiceCatalogItem, ServiceModule
from apps.core.models import AuditLog
from apps.core.permissions import owner_required
from apps.core.services.audit import record_audit


@owner_required
@require_http_methods(["GET"])
def service_settings(request):
    modules = ServiceModule.objects.annotate(item_count=Count("catalog_items"))
    items = ServiceCatalogItem.objects.select_related("module").order_by(
        "module__sort_order", "name"
    )
    return render(
        request,
        "catalog/service_settings.html",
        {"modules": modules, "items": items},
    )


@owner_required
@require_POST
def module_toggle(request, pk: int):
    service_module = get_object_or_404(ServiceModule, pk=pk)
    before = service_module.is_enabled
    service_module.is_enabled = not service_module.is_enabled
    service_module.save(update_fields=["is_enabled", "updated_at"])
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="catalog.ServiceModule",
        entity_id=service_module.pk,
        actor=request.user,
        before={"is_enabled": before},
        after={"is_enabled": service_module.is_enabled},
        reason=request.POST.get("reason", ""),
        request=request,
    )
    if service_module.is_enabled:
        messages.success(request, _("Module enabled. New jobs can use it again."))
    else:
        messages.success(
            request,
            _("Module disabled. New jobs are blocked; existing jobs can still be completed."),
        )
    return redirect("catalog:service_settings")


@owner_required
@require_http_methods(["GET", "POST"])
def item_create(request):
    form = CatalogItemForm(data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="catalog.ServiceCatalogItem",
            entity_id=item.pk,
            actor=request.user,
            after={"name": item.name, "module_id": item.module_id},
            request=request,
        )
        messages.success(request, _("Catalog item created."))
        return redirect("catalog:service_settings")
    return render(
        request,
        "catalog/item_form.html",
        {"form": form, "title": _("Add catalog item")},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def item_edit(request, pk: int):
    item = get_object_or_404(ServiceCatalogItem, pk=pk)
    form = CatalogItemForm(instance=item, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="catalog.ServiceCatalogItem",
            entity_id=item.pk,
            actor=request.user,
            after={"name": item.name, "is_active": item.is_active},
            request=request,
        )
        messages.success(request, _("Catalog item updated."))
        return redirect("catalog:service_settings")
    return render(
        request,
        "catalog/item_form.html",
        {"form": form, "title": _("Edit catalog item"), "item": item},
    )


@owner_required
@require_POST
def item_toggle(request, pk: int):
    item = get_object_or_404(ServiceCatalogItem, pk=pk)
    item.is_active = not item.is_active
    item.save(update_fields=["is_active", "updated_at"])
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="catalog.ServiceCatalogItem",
        entity_id=item.pk,
        actor=request.user,
        after={"is_active": item.is_active},
        request=request,
    )
    messages.success(request, _("Catalog item status changed."))
    return redirect("catalog:service_settings")
