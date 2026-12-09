from __future__ import annotations

import pytest
from django.urls import reverse

from apps.catalog.models import ServiceCatalogItem, ServiceModule
from apps.core.models import AuditLog
from apps.jobs.models import Job
from apps.jobs.services.exceptions import WorkflowError
from apps.jobs.services.lifecycle import transition_job

from .conftest import tomorrow

pytestmark = pytest.mark.django_db


def test_four_modules_are_seeded():
    codes = set(ServiceModule.objects.values_list("code", flat=True))
    assert {"electrical", "refrigerator", "ac", "plumbing"} <= codes


def test_module_toggle_is_audited(owner_client, service_module):
    response = owner_client.post(reverse("catalog:module_toggle", args=[service_module.pk]))
    assert response.status_code == 302
    service_module.refresh_from_db()
    assert service_module.is_enabled is False
    assert AuditLog.objects.filter(entity_type="catalog.ServiceModule").exists()


def test_disabled_module_blocks_new_jobs_but_allows_completion(
    service_module, job_creator, owner, owner_client
):
    job = job_creator(scheduled_start=tomorrow(10))
    service_module.is_enabled = False
    service_module.save()

    with pytest.raises(WorkflowError):
        job_creator(scheduled_start=tomorrow(14), service_module=service_module)

    transition_job(
        job,
        "complete",
        actor=owner,
        work_performed="Finished before module was disabled",
        correction_reason="Owner recorded the completion",
    )
    job.refresh_from_db()
    assert job.status == Job.Status.COMPLETED


def test_catalog_item_crud_views(owner_client, service_module):
    response = owner_client.post(
        reverse("catalog:item_create"),
        {
            "module": service_module.pk,
            "name": "AC servicing",
            "description": "",
            "default_duration_minutes": 90,
            "default_labor_charge": "1200.00",
            "default_warranty_days": 15,
            "is_active": "on",
        },
    )
    assert response.status_code == 302
    item = ServiceCatalogItem.objects.get(name="AC servicing")
    assert item.default_duration_minutes == 90

    response = owner_client.post(
        reverse("catalog:item_edit", args=[item.pk]),
        {
            "module": service_module.pk,
            "name": "AC servicing",
            "description": "",
            "default_duration_minutes": 120,
            "default_labor_charge": "1500.00",
            "default_warranty_days": 15,
            "is_active": "on",
        },
    )
    assert response.status_code == 302
    item.refresh_from_db()
    assert item.default_labor_charge == 1500

    owner_client.post(reverse("catalog:item_toggle", args=[item.pk]))
    item.refresh_from_db()
    assert item.is_active is False


def test_technician_cannot_toggle_modules(tech_client, service_module):
    response = tech_client.post(reverse("catalog:module_toggle", args=[service_module.pk]))
    assert response.status_code == 403
    service_module.refresh_from_db()
    assert service_module.is_enabled is True


def test_catalog_item_form_rejects_short_duration(owner_client, service_module):
    response = owner_client.post(
        reverse("catalog:item_create"),
        {
            "module": service_module.pk,
            "name": "Too short",
            "default_duration_minutes": 5,
            "default_labor_charge": "0",
        },
    )
    assert response.status_code == 200
    assert response.context["form"].errors["default_duration_minutes"]
