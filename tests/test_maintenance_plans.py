from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.customers.models import Customer
from apps.finance.models import Invoice
from apps.jobs.models import Job
from apps.maintenance.models import MaintenancePlan
from apps.maintenance.services import (
    MaintenanceError,
    create_plan,
    upcoming_plans,
)
from apps.reports.services import report_data

pytestmark = pytest.mark.django_db


def _plan_payload(customer, **overrides):
    today = timezone.localdate()
    data = {
        "customer": str(customer.pk),
        "title": "AC yearly plan",
        "start_date": (today - timedelta(days=10)).isoformat(),
        "end_date": (today + timedelta(days=365)).isoformat(),
        "visit_interval_days": "90",
        "next_visit_date": (today + timedelta(days=5)).isoformat(),
        "notes": "Two units",
        "is_active": "on",
    }
    data.update(overrides)
    return data


def test_owner_creates_maintenance_plan_without_creating_jobs_or_invoices(
    owner_client, owner, customer
):
    response = owner_client.post(reverse("maintenance:create"), _plan_payload(customer))

    assert response.status_code == 302
    plan = MaintenancePlan.objects.get()
    assert plan.customer == customer
    assert plan.title == "AC yearly plan"
    assert plan.created_by == owner
    assert plan.is_active is True
    assert plan.visit_due_soon is True
    assert AuditLog.objects.filter(
        action=AuditLog.Action.CREATE,
        entity_type="maintenance.MaintenancePlan",
        entity_id=str(plan.pk),
    ).exists()
    assert Job.objects.count() == 0
    assert Invoice.objects.count() == 0

    detail = owner_client.get(reverse("maintenance:detail", args=[plan.pk]))
    assert detail.status_code == 200
    assert "AC yearly plan" in detail.content.decode()


def test_plan_validation_rejects_bad_dates_interval_and_archived_customer(
    owner_client, owner, customer
):
    today = timezone.localdate()
    bad_payloads = [
        _plan_payload(
            customer,
            start_date=today.isoformat(),
            end_date=(today - timedelta(days=1)).isoformat(),
        ),
        _plan_payload(
            customer,
            next_visit_date=(today + timedelta(days=400)).isoformat(),
        ),
        _plan_payload(customer, visit_interval_days="0"),
        _plan_payload(customer, title=""),
    ]
    for payload in bad_payloads:
        response = owner_client.post(reverse("maintenance:create"), payload)
        assert response.status_code == 200
        assert MaintenancePlan.objects.count() == 0

    Customer.objects.filter(pk=customer.pk).update(is_active=False)
    customer.refresh_from_db()
    with pytest.raises(MaintenanceError):
        create_plan(
            customer=customer,
            title="Archived plan",
            start_date=today,
            end_date=today + timedelta(days=30),
            actor=owner,
        )


def test_owner_edits_plan_and_toggles_active(owner_client, owner, customer):
    today = timezone.localdate()
    plan = create_plan(
        customer=customer,
        title="Old plan",
        start_date=today,
        end_date=today + timedelta(days=60),
        next_visit_date=today + timedelta(days=10),
        actor=owner,
    )
    payload = _plan_payload(
        customer,
        title="Updated plan",
        start_date=today.isoformat(),
        end_date=(today + timedelta(days=120)).isoformat(),
        next_visit_date="",
    )
    payload.pop("is_active")
    response = owner_client.post(reverse("maintenance:edit", args=[plan.pk]), payload)

    assert response.status_code == 302
    plan.refresh_from_db()
    assert plan.title == "Updated plan"
    assert plan.is_active is False
    assert plan.next_visit_date is None
    assert AuditLog.objects.filter(
        action=AuditLog.Action.UPDATE,
        entity_type="maintenance.MaintenancePlan",
        entity_id=str(plan.pk),
    ).exists()


def test_plan_list_filters_by_status_and_search(owner_client, owner, customer):
    today = timezone.localdate()
    due = create_plan(
        customer=customer,
        title="AC service plan",
        start_date=today - timedelta(days=5),
        end_date=today + timedelta(days=200),
        next_visit_date=today + timedelta(days=3),
        actor=owner,
    )
    expired = create_plan(
        customer=customer,
        title="Old expired plan",
        start_date=today - timedelta(days=400),
        end_date=today - timedelta(days=1),
        actor=owner,
    )
    inactive = create_plan(
        customer=customer,
        title="Paused plan",
        start_date=today,
        end_date=today + timedelta(days=100),
        is_active=False,
        actor=owner,
    )
    ending = create_plan(
        customer=customer,
        title="Ending plan",
        start_date=today - timedelta(days=300),
        end_date=today + timedelta(days=10),
        actor=owner,
    )

    response = owner_client.get(reverse("maintenance:list"), {"status": "visit_due"})
    body = response.content.decode()
    assert response.status_code == 200
    assert due.title in body
    assert expired.title not in body
    assert inactive.title not in body

    expired_response = owner_client.get(reverse("maintenance:list"), {"status": "expired"})
    assert expired.title in expired_response.content.decode()
    assert due.title not in expired_response.content.decode()

    inactive_response = owner_client.get(reverse("maintenance:list"), {"status": "inactive"})
    assert inactive.title in inactive_response.content.decode()

    ending_response = owner_client.get(reverse("maintenance:list"), {"status": "ending_soon"})
    assert ending.title in ending_response.content.decode()
    assert due.title not in ending_response.content.decode()

    search = owner_client.get(reverse("maintenance:list"), {"q": customer.phone})
    assert search.context["page_obj"].paginator.count == 4


def test_upcoming_plans_and_report_include_due_plans_only(owner, customer):
    today = timezone.localdate()
    due = create_plan(
        customer=customer,
        title="Visit soon",
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=100),
        next_visit_date=today + timedelta(days=5),
        actor=owner,
    )
    ending = create_plan(
        customer=customer,
        title="Renew soon",
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=5),
        actor=owner,
    )
    create_plan(
        customer=customer,
        title="Inactive due",
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=100),
        next_visit_date=today + timedelta(days=5),
        is_active=False,
        actor=owner,
    )
    create_plan(
        customer=customer,
        title="Expired",
        start_date=today - timedelta(days=400),
        end_date=today - timedelta(days=1),
        actor=owner,
    )
    create_plan(
        customer=customer,
        title="Far away",
        start_date=today,
        end_date=today + timedelta(days=365),
        next_visit_date=today + timedelta(days=120),
        actor=owner,
    )

    plans = upcoming_plans(days=30)
    assert [plan.pk for plan in plans] == [due.pk, ending.pk]
    data = report_data(today, today)
    assert [plan.pk for plan in data["maintenance_plans_due"]] == [due.pk, ending.pk]


def test_technicians_cannot_open_maintenance_plans(tech_client, owner, customer):
    today = timezone.localdate()
    plan = create_plan(
        customer=customer,
        title="Private plan",
        start_date=today,
        end_date=today + timedelta(days=30),
        actor=owner,
    )
    assert tech_client.get(reverse("maintenance:list")).status_code == 403
    assert tech_client.get(reverse("maintenance:create")).status_code == 403
    assert tech_client.get(reverse("maintenance:detail", args=[plan.pk])).status_code == 403
    assert tech_client.get(reverse("maintenance:edit", args=[plan.pk])).status_code == 403


def test_anonymous_users_are_redirected_from_maintenance_plans(client):
    response = client.get(reverse("maintenance:list"))
    assert response.status_code == 302
    assert reverse("login") in response["Location"]


def test_plan_detail_offers_prefilled_job_and_links_after_save(
    owner_client, owner, customer, address, service_module
):
    today = timezone.localdate()
    next_visit = today + timedelta(days=5)
    plan = create_plan(
        customer=customer,
        title="AC yearly plan",
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=365),
        next_visit_date=next_visit,
        notes="Clean both units.",
        actor=owner,
    )

    detail = owner_client.get(reverse("maintenance:detail", args=[plan.pk]))
    assert detail.status_code == 200
    body = detail.content.decode()
    assert "Create job from plan" in body
    assert "No jobs created from this plan yet." in body

    create_url = reverse("jobs:create")
    prefill = owner_client.get(create_url, {"maintenance_plan": plan.pk})
    assert prefill.status_code == 200
    form = prefill.context["form"]
    assert form.initial["customer"] == customer.pk
    assert "AC yearly plan" in form.initial["problem_description"]
    assert "AC yearly plan" in form.initial["internal_notes"]
    assert "Clean both units." in form.initial["internal_notes"]
    assert prefill.context["source_maintenance_plan_id"] == plan.pk
    assert "Customer and plan details were copied." in prefill.content.decode()

    from .conftest import tomorrow

    payload = {
        "maintenance_plan": str(plan.pk),
        "customer": str(customer.pk),
        "service_module": str(service_module.pk),
        "problem_description": form.initial["problem_description"],
        "source": Job.Source.PHONE,
        "priority": Job.Priority.NORMAL,
        "scheduled_start": tomorrow(10).strftime("%Y-%m-%dT%H:%M"),
        "estimated_duration_minutes": "120",
        "status": Job.Status.CONFIRMED,
        "labor_charge": "0.00",
        "other_charge": "0.00",
        "discount_amount": "0.00",
        "internal_notes": form.initial["internal_notes"],
    }
    response = owner_client.post(create_url, payload)
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.maintenance_plan_id == plan.pk
    assert AuditLog.objects.filter(
        action=AuditLog.Action.UPDATE,
        entity_type="jobs.Job",
        entity_id=str(job.pk),
    ).exists()

    plan.refresh_from_db()
    assert plan.next_visit_date == next_visit

    detail = owner_client.get(reverse("maintenance:detail", args=[plan.pk]))
    assert job.job_number in detail.content.decode()
    job_detail = owner_client.get(reverse("jobs:detail", args=[job.pk]))
    assert "AC yearly plan" in job_detail.content.decode()


def test_inactive_or_expired_plan_cannot_prefill_or_link_job(
    owner_client, owner, customer, address, service_module
):
    today = timezone.localdate()
    inactive = create_plan(
        customer=customer,
        title="Paused plan",
        start_date=today,
        end_date=today + timedelta(days=100),
        is_active=False,
        actor=owner,
    )
    expired = create_plan(
        customer=customer,
        title="Expired plan",
        start_date=today - timedelta(days=400),
        end_date=today - timedelta(days=1),
        actor=owner,
    )
    create_url = reverse("jobs:create")
    for plan in (inactive, expired):
        detail = owner_client.get(reverse("maintenance:detail", args=[plan.pk]))
        assert "Create job from plan" not in detail.content.decode()
        prefill = owner_client.get(create_url, {"maintenance_plan": plan.pk})
        assert prefill.context["source_maintenance_plan_id"] is None
        assert "customer" not in prefill.context["form"].initial

    from .conftest import tomorrow

    payload = {
        "maintenance_plan": str(inactive.pk),
        "customer": str(customer.pk),
        "service_module": str(service_module.pk),
        "problem_description": "Manual job",
        "source": Job.Source.PHONE,
        "priority": Job.Priority.NORMAL,
        "scheduled_start": tomorrow(10).strftime("%Y-%m-%dT%H:%M"),
        "estimated_duration_minutes": "120",
        "status": Job.Status.CONFIRMED,
        "labor_charge": "0.00",
        "other_charge": "0.00",
        "discount_amount": "0.00",
    }
    response = owner_client.post(create_url, payload)
    assert response.status_code == 302, response.context["form"].errors
    assert Job.objects.get().maintenance_plan_id is None


def test_customer_detail_lists_plans_and_new_plan_prefills_customer(owner_client, owner, customer):
    today = timezone.localdate()
    plan = create_plan(
        customer=customer,
        title="AC yearly plan",
        start_date=today,
        end_date=today + timedelta(days=5),
        next_visit_date=today + timedelta(days=5),
        actor=owner,
    )
    detail = owner_client.get(reverse("customers:detail", args=[customer.pk]))
    assert detail.status_code == 200
    body = detail.content.decode()
    assert plan.title in body
    assert "Ending soon" in body
    assert f"{reverse('maintenance:create')}?customer={customer.pk}" in body

    create = owner_client.get(reverse("maintenance:create"), {"customer": customer.pk})
    assert str(create.context["form"].initial["customer"]) == str(customer.pk)


def test_owner_dashboard_shows_due_maintenance_plans_for_owner_only(
    owner_client, owner, customer, technician
):
    from django.test import Client

    today = timezone.localdate()
    plan = create_plan(
        customer=customer,
        title="AC yearly plan",
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=100),
        next_visit_date=today + timedelta(days=3),
        actor=owner,
    )
    renewal = create_plan(
        customer=customer,
        title="Renewal plan",
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=5),
        actor=owner,
    )
    owner_response = owner_client.get(reverse("dashboard"))
    body = owner_response.content.decode()
    assert owner_response.status_code == 200
    assert plan.title in body
    assert renewal.title in body
    assert "Visit due soon" in body
    assert "Ending soon" in body
    assert "maintenance plans due" in body

    tech = Client()
    tech.force_login(technician.user)
    tech_response = tech.get(reverse("dashboard"))
    assert tech_response.status_code == 200
    assert tech_response.context["maintenance_attention"] is None
    assert plan.title not in tech_response.content.decode()


def test_archived_customer_cannot_prefill_plan_or_choose_in_new_plan_form(
    owner_client, owner, customer
):
    today = timezone.localdate()
    plan = create_plan(
        customer=customer,
        title="AC yearly plan",
        start_date=today,
        end_date=today + timedelta(days=100),
        next_visit_date=today + timedelta(days=5),
        actor=owner,
    )
    Customer.objects.filter(pk=customer.pk).update(is_active=False)
    customer.refresh_from_db()

    create = owner_client.get(reverse("maintenance:create"), {"customer": customer.pk})
    assert "customer" not in create.context["form"].initial
    assert customer not in create.context["form"].fields["customer"].queryset

    prefill = owner_client.get(reverse("jobs:create"), {"maintenance_plan": plan.pk})
    assert prefill.context["source_maintenance_plan_id"] is None
    assert "customer" not in prefill.context["form"].initial

    edit = owner_client.get(reverse("maintenance:edit", args=[plan.pk]))
    assert edit.status_code == 200
    assert customer in edit.context["form"].fields["customer"].queryset
