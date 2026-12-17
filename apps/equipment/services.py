"""Equipment rules (BUSINESS_RULES.md §8, DATABASE.md §9).

Reusable tools are separate from job parts. Retirement keeps history; rows are
never hard-deleted. Maintenance cost only affects profit when recorded as an
Expense (the register row is operational history).
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import AuditLog
from apps.core.services.audit import record_audit, snapshot
from apps.equipment.models import Equipment, EquipmentMaintenance
from apps.finance.money import money


class EquipmentError(Exception):
    """An equipment rule was violated."""


_AUDIT_FIELDS = [
    "code",
    "name",
    "category",
    "brand",
    "model",
    "serial_number",
    "purchase_date",
    "purchase_price",
    "condition",
    "status",
    "assigned_employee_id",
]


def create_equipment(
    *,
    name: str,
    category: str = Equipment.Category.OTHER,
    brand: str = "",
    model: str = "",
    serial_number: str = "",
    purchase_date=None,
    purchase_price=None,
    condition: str = Equipment.Condition.GOOD,
    notes: str = "",
    actor=None,
    request=None,
) -> Equipment:
    if not (name or "").strip():
        raise EquipmentError(_("Equipment name is required."))
    if category not in Equipment.Category.values:
        raise EquipmentError(_("Unknown equipment category."))
    if condition not in Equipment.Condition.values:
        raise EquipmentError(_("Unknown equipment condition."))
    with transaction.atomic():
        equipment = Equipment.objects.create(
            name=name.strip(),
            category=category,
            brand=(brand or "").strip(),
            model=(model or "").strip(),
            serial_number=(serial_number or "").strip(),
            purchase_date=purchase_date,
            purchase_price=money(purchase_price) if purchase_price else None,
            condition=condition,
            notes=(notes or "").strip(),
        )
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="equipment.Equipment",
            entity_id=equipment.pk,
            actor=actor,
            after=snapshot(equipment, _AUDIT_FIELDS),
            request=request,
        )
    return equipment


def update_equipment(
    equipment: Equipment,
    *,
    name: str,
    category: str,
    brand: str = "",
    model: str = "",
    serial_number: str = "",
    purchase_date=None,
    purchase_price=None,
    condition: str = Equipment.Condition.GOOD,
    notes: str = "",
    actor=None,
    request=None,
) -> Equipment:
    if not (name or "").strip():
        raise EquipmentError(_("Equipment name is required."))
    with transaction.atomic():
        equipment = Equipment.objects.select_for_update().get(pk=equipment.pk)
        if equipment.status == Equipment.Status.RETIRED:
            raise EquipmentError(_("Retired equipment cannot be edited."))
        before = snapshot(equipment, _AUDIT_FIELDS)
        equipment.name = name.strip()
        equipment.category = category
        equipment.brand = (brand or "").strip()
        equipment.model = (model or "").strip()
        equipment.serial_number = (serial_number or "").strip()
        equipment.purchase_date = purchase_date
        equipment.purchase_price = money(purchase_price) if purchase_price else None
        equipment.condition = condition
        equipment.notes = (notes or "").strip()
        equipment.save()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="equipment.Equipment",
            entity_id=equipment.pk,
            actor=actor,
            before=before,
            after=snapshot(equipment, _AUDIT_FIELDS),
            request=request,
        )
    return equipment


def assign_equipment(equipment: Equipment, employee, *, actor=None, request=None) -> Equipment:
    with transaction.atomic():
        equipment = Equipment.objects.select_for_update().get(pk=equipment.pk)
        if equipment.status == Equipment.Status.RETIRED:
            raise EquipmentError(_("Retired equipment cannot be assigned."))
        if employee is not None and not employee.is_active:
            raise EquipmentError(_("Inactive employees cannot receive equipment."))
        before = snapshot(equipment, ["status", "assigned_employee_id"])
        equipment.assigned_employee = employee
        equipment.status = (
            Equipment.Status.ASSIGNED if employee is not None else Equipment.Status.AVAILABLE
        )
        equipment.save(update_fields=["assigned_employee", "status", "updated_at"])
        record_audit(
            action=AuditLog.Action.STATUS_CHANGE,
            entity_type="equipment.Equipment",
            entity_id=equipment.pk,
            actor=actor,
            before=before,
            after=snapshot(equipment, ["status", "assigned_employee_id"]),
            request=request,
        )
    return equipment


def retire_equipment(equipment: Equipment, *, reason: str, actor=None, request=None) -> Equipment:
    if not (reason or "").strip():
        raise EquipmentError(_("A retirement reason is required."))
    with transaction.atomic():
        equipment = Equipment.objects.select_for_update().get(pk=equipment.pk)
        if equipment.status == Equipment.Status.RETIRED:
            raise EquipmentError(_("This equipment is already retired."))
        before = snapshot(equipment, ["status", "assigned_employee_id"])
        equipment.status = Equipment.Status.RETIRED
        equipment.assigned_employee = None
        equipment.condition = Equipment.Condition.OUT_OF_SERVICE
        equipment.save(update_fields=["status", "assigned_employee", "condition", "updated_at"])
        record_audit(
            action=AuditLog.Action.STATUS_CHANGE,
            entity_type="equipment.Equipment",
            entity_id=equipment.pk,
            actor=actor,
            before=before,
            after=snapshot(equipment, ["status", "condition"]),
            reason=reason.strip(),
            request=request,
        )
    return equipment


def record_maintenance(
    equipment: Equipment,
    *,
    maintenance_type: str,
    performed_on,
    cost=0,
    vendor: str = "",
    description: str = "",
    next_due_date=None,
    actor=None,
    request=None,
) -> EquipmentMaintenance:
    if maintenance_type not in EquipmentMaintenance.Type.values:
        raise EquipmentError(_("Unknown maintenance type."))
    if cost is not None and money(cost) < 0:
        raise EquipmentError(_("Maintenance cost cannot be negative."))
    with transaction.atomic():
        equipment = Equipment.objects.select_for_update().get(pk=equipment.pk)
        if equipment.status == Equipment.Status.RETIRED:
            raise EquipmentError(_("Retired equipment keeps history but takes no new work."))
        record = EquipmentMaintenance.objects.create(
            equipment=equipment,
            maintenance_type=maintenance_type,
            performed_on=performed_on or timezone.localdate(),
            cost=money(cost or 0),
            vendor=(vendor or "").strip(),
            description=(description or "").strip(),
            next_due_date=next_due_date,
            recorded_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
        # An existing assignment survives routine maintenance.
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="equipment.EquipmentMaintenance",
            entity_id=record.pk,
            actor=actor,
            after=snapshot(
                record,
                ["equipment_id", "maintenance_type", "performed_on", "cost", "next_due_date"],
            ),
            request=request,
        )
    return record


def maintenance_due(*, days: int = 30, limit: int = 10):
    """Equipment whose latest maintenance record sets a due date within ``days``."""
    today = timezone.localdate()
    cutoff = today + timedelta(days=days)
    latest = EquipmentMaintenance.objects.filter(equipment=OuterRef("pk")).order_by(
        "-performed_on", "-id"
    )
    queryset = (
        Equipment.objects.exclude(status=Equipment.Status.RETIRED)
        .annotate(next_due=Subquery(latest.values("next_due_date")[:1]))
        .filter(next_due__isnull=False, next_due__lte=cutoff)
        .select_related("assigned_employee")
        .order_by("next_due", "code")
    )
    return list(queryset[:limit])


def equipment_summary() -> dict[str, int]:
    """Read-only counts for the dashboard shell."""
    return {
        "available": Equipment.objects.filter(status=Equipment.Status.AVAILABLE).count(),
        "assigned": Equipment.objects.filter(status=Equipment.Status.ASSIGNED).count(),
        "in_maintenance": Equipment.objects.filter(status=Equipment.Status.IN_MAINTENANCE).count(),
        "retired": Equipment.objects.filter(status=Equipment.Status.RETIRED).count(),
    }
