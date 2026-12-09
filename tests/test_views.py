from __future__ import annotations

import json

import pytest
from django.urls import reverse

from apps.jobs.models import Job

from .conftest import tomorrow

pytestmark = pytest.mark.django_db


def _job_form_data(customer, module, **overrides):
    data = {
        "customer": customer.pk,
        "service_module": module.pk,
        "problem_description": "Fan is making noise",
        "source": Job.Source.PHONE,
        "priority": Job.Priority.NORMAL,
        "scheduled_start": tomorrow(10).strftime("%Y-%m-%dT%H:%M"),
        "estimated_duration_minutes": 120,
        "status": Job.Status.CONFIRMED,
        "labor_charge": "500.00",
        "other_charge": "0.00",
        "discount_amount": "0.00",
    }
    data.update(overrides)
    return data


def test_owner_pages_render(owner_client, customer, address, service_module, job_creator):
    job = job_creator(scheduled_start=tomorrow(10))
    pages = [
        reverse("dashboard"),
        reverse("jobs:list"),
        reverse("jobs:create"),
        reverse("jobs:detail", args=[job.pk]),
        reverse("jobs:edit", args=[job.pk]),
        reverse("jobs:customer_history", args=[customer.pk]),
        reverse("customers:list"),
        reverse("customers:create"),
        reverse("customers:detail", args=[customer.pk]),
        reverse("customers:edit", args=[customer.pk]),
        reverse("customers:address_create", args=[customer.pk]),
        reverse("business_settings"),
        reverse("employee_list"),
        reverse("employee_create"),
        reverse("user_list"),
        reverse("user_create"),
        reverse("audit_list"),
        reverse("catalog:service_settings"),
        reverse("catalog:item_create"),
        reverse("profile"),
        reverse("password_change"),
        reverse("more"),
    ]
    for url in pages:
        response = owner_client.get(url)
        assert response.status_code == 200, url


def test_technician_dashboard_only_lists_assigned_jobs(tech_client, technician, job_creator, owner):
    from django.utils import timezone

    from apps.core.models import Employee

    other = Employee.objects.create(full_name="Tech Two", can_be_assigned_jobs=True)
    mine = job_creator(scheduled_start=tomorrow(10), technician=technician)
    job_creator(scheduled_start=tomorrow(13), technician=other)
    now = timezone.now()
    for job in (mine,):
        job.scheduled_start = now
        job.save(update_fields=["scheduled_start"])
    other_job = Job.objects.exclude(pk=mine.pk).get()
    other_job.scheduled_start = now
    other_job.save(update_fields=["scheduled_start"])

    response = tech_client.get(reverse("dashboard"))
    assert response.status_code == 200
    assert list(response.context["jobs"]) == [mine]


def test_technician_cannot_see_unassigned_job(tech_client, technician, job_creator):
    job = job_creator(scheduled_start=tomorrow(10), technician=technician)
    assert tech_client.get(reverse("jobs:detail", args=[job.pk])).status_code == 200

    from apps.core.models import Employee

    other = Employee.objects.create(full_name="Tech Two", can_be_assigned_jobs=True)
    other_job = job_creator(scheduled_start=tomorrow(13), technician=other)
    assert tech_client.get(reverse("jobs:detail", args=[other_job.pk])).status_code == 404


def test_create_job_through_the_form(owner_client, customer, address, service_module):
    response = owner_client.post(
        reverse("jobs:create"),
        _job_form_data(customer, service_module),
    )
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.customer == customer
    assert job.address_snapshot == address.full_address()
    assert job.status == Job.Status.CONFIRMED
    assert job.labor_charge == 500


def test_create_job_form_reports_scheduling_conflict(
    owner_client, customer, address, service_module, job_creator
):
    from apps.core.models import BusinessSettings

    settings_obj = BusinessSettings.get_solo()
    settings_obj.daily_job_limit = 1
    settings_obj.save()
    job_creator(scheduled_start=tomorrow(10))

    response = owner_client.post(
        reverse("jobs:create"),
        _job_form_data(customer, service_module),
    )
    assert response.status_code == 200
    errors = " ".join(response.context["form"].non_field_errors())
    assert "daily job limit" in errors


def test_job_list_filters(owner_client, customer, job_creator, service_module):
    first = job_creator(scheduled_start=tomorrow(10))
    second = job_creator(scheduled_start=tomorrow(13))
    second.status = Job.Status.CANCELLED
    second.save(update_fields=["status"])

    response = owner_client.get(reverse("jobs:list"), {"status": Job.Status.CONFIRMED})
    assert list(response.context["page_obj"]) == [first]

    response = owner_client.get(reverse("jobs:list"), {"q": first.job_number})
    assert list(response.context["page_obj"]) == [first]

    response = owner_client.get(reverse("jobs:list"), {"module": service_module.pk})
    assert response.status_code == 200
    assert response.context["page_obj"].paginator.count == 2


def test_job_list_search_by_customer_phone(owner_client, customer, job_creator):
    job_creator(scheduled_start=tomorrow(10))
    response = owner_client.get(reverse("jobs:list"), {"q": customer.phone})
    assert response.context["page_obj"].paginator.count == 1


def test_status_action_endpoint(owner_client, job_creator, owner):
    from datetime import timedelta

    from django.utils import timezone

    job = job_creator(scheduled_start=tomorrow(10))
    job.status = Job.Status.IN_PROGRESS
    job.started_at = timezone.now() - timedelta(hours=1)
    job.save(update_fields=["status", "started_at"])

    response = owner_client.post(
        reverse("jobs:status_action", args=[job.pk]),
        {"action": "complete", "work_performed": "Replaced capacitor"},
    )
    assert response.status_code == 302
    job.refresh_from_db()
    assert job.status == Job.Status.COMPLETED


def test_status_action_reports_workflow_error(owner_client, job_creator):
    job = job_creator(scheduled_start=tomorrow(10))
    response = owner_client.post(
        reverse("jobs:status_action", args=[job.pk]),
        {"action": "cancel", "reason": ""},
        follow=True,
    )
    assert response.status_code == 200
    job.refresh_from_db()
    assert job.status == Job.Status.CONFIRMED


def test_reschedule_view(owner_client, job_creator):
    job = job_creator(scheduled_start=tomorrow(10))
    response = owner_client.post(
        reverse("jobs:reschedule", args=[job.pk]),
        {
            "scheduled_start": tomorrow(14).strftime("%Y-%m-%dT%H:%M"),
            "estimated_duration_minutes": 120,
            "reason": "Customer request",
        },
    )
    assert response.status_code == 302
    job.refresh_from_db()
    assert job.reschedule_count == 1
    assert job.scheduled_start == tomorrow(14)


def test_task_and_part_endpoints(owner_client, job_creator):
    job = job_creator(scheduled_start=tomorrow(10))
    response = owner_client.post(
        reverse("jobs:task_add", args=[job.pk]),
        {"label": "Bring ladder"},
    )
    assert response.status_code == 302
    task = job.tasks.get(label="Bring ladder")
    owner_client.post(reverse("jobs:task_toggle", args=[job.pk, task.pk]))
    task.refresh_from_db()
    assert task.is_done is True

    response = owner_client.post(
        reverse("jobs:part_add", args=[job.pk]),
        {
            "part_name": "Capacitor",
            "quantity": "1",
            "purchaser": "business",
            "unit": "pcs",
            "actual_unit_price": "300.00",
            "customer_unit_price": "400.00",
        },
    )
    assert response.status_code == 302
    assert job.parts.count() == 1


def test_technician_cannot_open_customer_history(tech_client, customer):
    assert tech_client.get(reverse("jobs:customer_history", args=[customer.pk])).status_code == 403


def test_manifest_is_valid_json(client):
    response = client.get(reverse("manifest"))
    assert response.status_code == 200
    assert response["Content-Type"] == "application/manifest+json"
    data = json.loads(response.content)
    assert data["start_url"] == "/"
    assert {icon["sizes"] for icon in data["icons"]} == {"192x192", "512x512"}


def test_service_worker_is_served_from_root(client):
    response = client.get(reverse("service_worker"))
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/javascript")
    assert response["Service-Worker-Allowed"] == "/"
    assert response["Cache-Control"] == "no-cache"


def test_offline_page_is_public(client):
    response = client.get(reverse("offline"))
    assert response.status_code == 200
    assert b"offline" in response.content.lower()


def test_healthz_is_public(client):
    response = client.get(reverse("healthz"))
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_bengali_interface_renders(owner, owner_client):
    owner.language = "bn"
    owner.save(update_fields=["language"])
    response = owner_client.get(reverse("dashboard"))
    assert response.status_code == 200
    content = response.content.decode()
    assert "আজ" in content  # "Today"
    assert "নতুন কাজ" in content  # "New job"
