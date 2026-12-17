from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.equipment.models import Equipment
from apps.equipment.services import create_equipment, record_maintenance
from apps.finance.models import Invoice
from apps.finance.services.invoices import generate_draft_invoice, issue_invoice
from apps.jobs.models import Job
from apps.reports.services import equipment_maintenance_due

from .conftest import tomorrow

pytestmark = pytest.mark.django_db


def test_job_list_filters_priority_and_unassigned(owner_client, job_creator, technician):
    urgent = job_creator(scheduled_start=tomorrow(10), priority=Job.Priority.URGENT)
    normal = job_creator(scheduled_start=tomorrow(13))
    assigned = job_creator(
        scheduled_start=tomorrow(10) + timedelta(days=1),
        technician=technician,
        priority=Job.Priority.URGENT,
    )

    response = owner_client.get(reverse("jobs:list"), {"priority": "urgent"})
    body = response.content.decode()
    assert urgent.job_number in body
    assert assigned.job_number in body
    assert normal.job_number not in body

    response = owner_client.get(reverse("jobs:list"), {"technician": "unassigned"})
    body = response.content.decode()
    assert urgent.job_number in body
    assert normal.job_number in body
    assert assigned.job_number not in body

    response = owner_client.get(
        reverse("jobs:list"), {"technician": str(technician.pk), "priority": "urgent"}
    )
    body = response.content.decode()
    assert assigned.job_number in body
    assert urgent.job_number not in body


def test_urgent_badge_shows_in_list_and_detail(owner_client, job_creator):
    job = job_creator(scheduled_start=None, priority=Job.Priority.URGENT)

    list_response = owner_client.get(reverse("jobs:list"))
    detail_response = owner_client.get(reverse("jobs:detail", args=[job.pk]))

    assert "Urgent" in list_response.content.decode()
    assert "Urgent" in detail_response.content.decode()


def test_job_detail_shows_warranty_status_for_original_job(owner_client, job_creator):
    today = timezone.localdate()
    active = job_creator(scheduled_start=None)
    Job.objects.filter(pk=active.pk).update(
        warranty_days=30, warranty_ends_on=today + timedelta(days=5)
    )
    expired = job_creator(scheduled_start=None)
    Job.objects.filter(pk=expired.pk).update(
        warranty_days=30, warranty_ends_on=today - timedelta(days=1)
    )

    active_body = owner_client.get(reverse("jobs:detail", args=[active.pk])).content.decode()
    expired_body = owner_client.get(reverse("jobs:detail", args=[expired.pk])).content.decode()

    assert "Warranty" in active_body
    assert "Active" in active_body
    assert "Expired" in expired_body


def test_dashboard_lists_overdue_invoices_for_owner(owner_client, job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)
    Invoice.objects.filter(pk=invoice.pk).update(due_date=timezone.localdate() - timedelta(days=3))

    response = owner_client.get(reverse("dashboard"))
    body = response.content.decode()

    assert response.status_code == 200
    assert "Invoice overdue" in body
    assert invoice.number in body


def test_dashboard_finance_attention_is_owner_only(tech_client, job_creator, owner, technician):
    job = job_creator(scheduled_start=None, technician=technician, labor_charge=Decimal("500.00"))
    invoice = issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)
    Invoice.objects.filter(pk=invoice.pk).update(due_date=timezone.localdate() - timedelta(days=3))

    response = tech_client.get(reverse("dashboard"))

    assert response.status_code == 200
    assert response.context["finance_attention"] is None
    assert invoice.number not in response.content.decode()


def test_equipment_maintenance_due_uses_latest_record(owner, owner_client):
    today = timezone.localdate()
    due = create_equipment(name="Multimeter", actor=owner)
    record_maintenance(
        due,
        maintenance_type="service",
        performed_on=today - timedelta(days=30),
        next_due_date=today + timedelta(days=5),
        actor=owner,
    )
    record_maintenance(
        due,
        maintenance_type="service",
        performed_on=today,
        next_due_date=today + timedelta(days=60),
        actor=owner,
    )
    overdue = create_equipment(name="Drill", actor=owner)
    record_maintenance(
        overdue,
        maintenance_type="inspection",
        performed_on=today - timedelta(days=90),
        next_due_date=today - timedelta(days=2),
        actor=owner,
    )
    retired = create_equipment(name="Old meter", actor=owner)
    record_maintenance(
        retired,
        maintenance_type="service",
        performed_on=today - timedelta(days=30),
        next_due_date=today,
        actor=owner,
    )
    Equipment.objects.filter(pk=retired.pk).update(status=Equipment.Status.RETIRED)

    rows = equipment_maintenance_due()

    assert [row.pk for row in rows] == [overdue.pk]

    response = owner_client.get(reverse("reports:overview"))
    body = response.content.decode()
    assert response.status_code == 200
    assert "Equipment service due" in body
    assert overdue.code in body
    assert "Overdue" in body
