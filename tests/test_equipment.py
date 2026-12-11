from __future__ import annotations

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.core.models import AuditLog, Employee
from apps.equipment.models import Equipment
from apps.equipment.services import (
    EquipmentError,
    assign_equipment,
    create_equipment,
    record_maintenance,
    retire_equipment,
    update_equipment,
)

LIST_URL = reverse("equipment:list")


def _equipment(owner, **overrides):
    data = {
        "name": "Digital multimeter",
        "category": Equipment.Category.MEASURING,
        "brand": "Fluke",
        "model": "117",
        "purchase_price": Decimal("12000.00"),
        "actor": owner,
    }
    data.update(overrides)
    return create_equipment(**data)


@pytest.mark.django_db
def test_create_equipment_numbers_and_audits(owner):
    equipment = _equipment(owner)

    assert equipment.code.startswith("EQP-")
    assert equipment.status == Equipment.Status.AVAILABLE
    audit = AuditLog.objects.get(entity_type="equipment.Equipment", entity_id=str(equipment.pk))
    assert audit.action == AuditLog.Action.CREATE
    assert audit.after["code"] == equipment.code


@pytest.mark.django_db
def test_equipment_codes_increment(owner):
    first = _equipment(owner)
    second = _equipment(owner, name="Pipe wrench")

    assert first.code != second.code
    assert int(second.code.split("-")[1]) == int(first.code.split("-")[1]) + 1


@pytest.mark.django_db
def test_assign_and_release_equipment(owner):
    employee = Employee.objects.create(full_name="Tech One", phone="01700000002")
    equipment = _equipment(owner)

    assign_equipment(equipment, employee, actor=owner)
    equipment.refresh_from_db()
    assert equipment.status == Equipment.Status.ASSIGNED
    assert equipment.assigned_employee == employee

    assign_equipment(equipment, None, actor=owner)
    equipment.refresh_from_db()
    assert equipment.status == Equipment.Status.AVAILABLE
    assert equipment.assigned_employee is None


@pytest.mark.django_db
def test_inactive_employee_cannot_receive_equipment(owner):
    employee = Employee.objects.create(full_name="Ex Tech", phone="01700000003", is_active=False)
    equipment = _equipment(owner)

    with pytest.raises(EquipmentError):
        assign_equipment(equipment, employee, actor=owner)


@pytest.mark.django_db
def test_retire_keeps_history_and_blocks_new_work(owner):
    employee = Employee.objects.create(full_name="Tech One", phone="01700000002")
    equipment = _equipment(owner)
    assign_equipment(equipment, employee, actor=owner)

    retire_equipment(equipment, reason="Burned out", actor=owner)
    equipment.refresh_from_db()

    assert equipment.status == Equipment.Status.RETIRED
    assert equipment.assigned_employee is None
    assert equipment.condition == Equipment.Condition.OUT_OF_SERVICE
    audit = AuditLog.objects.get(
        entity_type="equipment.Equipment",
        entity_id=str(equipment.pk),
        action=AuditLog.Action.STATUS_CHANGE,
        reason="Burned out",
    )
    assert audit.after["status"] == Equipment.Status.RETIRED
    assert Equipment.objects.filter(pk=equipment.pk).exists()

    with pytest.raises(EquipmentError):
        assign_equipment(equipment, employee, actor=owner)
    with pytest.raises(EquipmentError):
        record_maintenance(
            equipment,
            maintenance_type="service",
            performed_on=equipment.created_at.date(),
            actor=owner,
        )
    with pytest.raises(EquipmentError):
        retire_equipment(equipment, reason="Again", actor=owner)


@pytest.mark.django_db
def test_retire_requires_reason(owner):
    equipment = _equipment(owner)
    with pytest.raises(EquipmentError):
        retire_equipment(equipment, reason="   ", actor=owner)


@pytest.mark.django_db
def test_maintenance_is_recorded_and_audited(owner):
    equipment = _equipment(owner)
    record = record_maintenance(
        equipment,
        maintenance_type="service",
        performed_on=equipment.created_at.date(),
        cost=Decimal("350.00"),
        vendor="Service shop",
        description="Calibration",
        actor=owner,
    )

    assert record.cost == Decimal("350.00")
    assert equipment.maintenance_records.count() == 1
    assert AuditLog.objects.filter(
        entity_type="equipment.EquipmentMaintenance", entity_id=str(record.pk)
    ).exists()

    with pytest.raises(EquipmentError):
        record_maintenance(
            equipment,
            maintenance_type="service",
            performed_on=equipment.created_at.date(),
            cost=Decimal("-1.00"),
            actor=owner,
        )


@pytest.mark.django_db
def test_update_equipment_is_audited(owner):
    equipment = _equipment(owner)
    update_equipment(
        equipment,
        name="Digital multimeter (updated)",
        category=Equipment.Category.POWER_TOOLS,
        condition=Equipment.Condition.FAIR,
        actor=owner,
    )
    equipment.refresh_from_db()
    assert equipment.name == "Digital multimeter (updated)"
    assert equipment.category == Equipment.Category.POWER_TOOLS
    assert AuditLog.objects.filter(
        entity_type="equipment.Equipment",
        entity_id=str(equipment.pk),
        action=AuditLog.Action.UPDATE,
    ).exists()


@pytest.mark.django_db
def test_equipment_pages_render_and_filter(owner_client, owner):
    _equipment(owner)
    _equipment(owner, name="Pipe wrench", category=Equipment.Category.PLUMBING_TOOLS)

    response = owner_client.get(LIST_URL)
    assert response.status_code == 200
    assert b"Digital multimeter" in response.content
    assert b"Pipe wrench" in response.content

    response = owner_client.get(LIST_URL, {"category": "plumbing_tools"})
    assert b"Pipe wrench" in response.content
    assert b"Digital multimeter" not in response.content

    equipment = Equipment.objects.get(name="Digital multimeter")
    response = owner_client.get(reverse("equipment:detail", args=[equipment.pk]))
    assert response.status_code == 200
    assert equipment.code.encode() in response.content


@pytest.mark.django_db
def test_equipment_create_and_retire_via_views(owner_client):
    response = owner_client.post(
        reverse("equipment:create"),
        {
            "name": "Vacuum pump",
            "category": "refrigerant",
            "brand": "Value",
            "model": "",
            "serial_number": "",
            "purchase_date": "",
            "purchase_price": "8500.00",
            "condition": "new",
            "notes": "",
        },
    )
    assert response.status_code == 302
    equipment = Equipment.objects.get(name="Vacuum pump")
    assert equipment.purchase_price == Decimal("8500.00")

    response = owner_client.post(
        reverse("equipment:retire", args=[equipment.pk]), {"reason": "Old and unsafe"}
    )
    assert response.status_code == 302
    equipment.refresh_from_db()
    assert equipment.status == Equipment.Status.RETIRED


@pytest.mark.django_db
def test_technician_cannot_access_equipment(tech_client):
    assert tech_client.get(LIST_URL).status_code == 403
