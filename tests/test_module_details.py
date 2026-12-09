from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.catalog.models import ServiceModule
from apps.core.models import AuditLog
from apps.jobs.models import Job
from apps.services.ac.models import ACJobInfo
from apps.services.electrical.models import ElectricalJobInfo

DETAILS_URL = "jobs:module_details"


def _payload(**overrides):
    data = {
        "wiring_type": "concealed",
        "circuit_points": "3",
        "voltage_reading": "230V",
        "insulation_test_result": "> 1 MΩ",
        "safety_checks_done": "on",
        "notes": "Checked earthing.",
    }
    data.update(overrides)
    return data


def _ac_payload(**overrides):
    data = {
        "unit_type": "split",
        "tonnage": "1.50",
        "gas_type": "R32",
        "service_kind": "service",
        "pressure_readings": "Low 60 psi / High 220 psi",
        "cleaning_done": "on",
        "electrical_check": "Voltage stable, earthing OK",
        "notes": "Drain line cleared.",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
def test_electrical_section_renders_on_detail(owner_client, job_creator):
    job = job_creator(scheduled_start=None)
    response = owner_client.get(reverse("jobs:detail", args=[job.pk]))
    assert response.status_code == 200
    assert b"Electrical details" in response.content
    assert b'name="voltage_reading"' in response.content
    assert b'name="safety_checks_done"' in response.content


@pytest.mark.django_db
def test_extension_creates_and_updates_once(owner_client, job_creator):
    job = job_creator(scheduled_start=None)

    response = owner_client.post(reverse(DETAILS_URL, args=[job.pk]), _payload())
    assert response.status_code == 302
    info = ElectricalJobInfo.objects.get(job=job)
    assert info.wiring_type == "concealed"
    assert info.circuit_points == 3
    assert info.safety_checks_done is True
    assert AuditLog.objects.filter(entity_type="services_electrical.ElectricalJobInfo").count() == 1

    response = owner_client.post(
        reverse(DETAILS_URL, args=[job.pk]),
        _payload(voltage_reading="228V", safety_checks_done=""),
    )
    assert response.status_code == 302
    assert ElectricalJobInfo.objects.filter(job=job).count() == 1
    info.refresh_from_db()
    assert info.voltage_reading == "228V"
    assert info.safety_checks_done is False
    assert AuditLog.objects.filter(entity_type="services_electrical.ElectricalJobInfo").count() == 2


@pytest.mark.django_db
def test_invalid_extension_rerenders_detail_with_errors(owner_client, job_creator):
    job = job_creator(scheduled_start=None)
    response = owner_client.post(
        reverse(DETAILS_URL, args=[job.pk]),
        _payload(circuit_points="not-a-number"),
    )
    assert response.status_code == 200
    assert b"Electrical details" in response.content
    assert b"Enter a whole number" in response.content
    assert not ElectricalJobInfo.objects.filter(job=job).exists()


@pytest.mark.django_db
def test_other_module_has_no_details_form(owner_client, job_creator):
    fridge_module = ServiceModule.objects.get(code="refrigerator")
    job = job_creator(service_module=fridge_module, scheduled_start=None)

    response = owner_client.get(reverse("jobs:detail", args=[job.pk]))
    assert response.status_code == 200
    assert b"Electrical details" not in response.content

    response = owner_client.post(reverse(DETAILS_URL, args=[job.pk]), _payload())
    assert response.status_code == 404
    assert not ElectricalJobInfo.objects.filter(job=job).exists()


@pytest.mark.django_db
def test_extension_model_rejects_wrong_module(job_creator):
    ac_module = ServiceModule.objects.get(code="ac")
    job = job_creator(service_module=ac_module, scheduled_start=None)
    info = ElectricalJobInfo(job=job)
    with pytest.raises(ValidationError):
        info.full_clean()


@pytest.mark.django_db
def test_technician_can_edit_assigned_job(tech_client, job_creator, technician):
    job = job_creator(scheduled_start=None, technician=technician)
    response = tech_client.post(reverse(DETAILS_URL, args=[job.pk]), _payload())
    assert response.status_code == 302
    assert ElectricalJobInfo.objects.filter(job=job).exists()


@pytest.mark.django_db
def test_technician_cannot_edit_unassigned_job(tech_client, job_creator):
    job = job_creator(scheduled_start=None)
    response = tech_client.post(reverse(DETAILS_URL, args=[job.pk]), _payload())
    assert response.status_code == 404
    assert not ElectricalJobInfo.objects.filter(job=job).exists()


@pytest.mark.django_db
def test_disabled_module_keeps_existing_job_editable(owner_client, job_creator, service_module):
    job = job_creator(scheduled_start=None)
    service_module.is_enabled = False
    service_module.save(update_fields=["is_enabled"])

    response = owner_client.post(reverse(DETAILS_URL, args=[job.pk]), _payload())
    assert response.status_code == 302
    assert ElectricalJobInfo.objects.filter(job=job).exists()


@pytest.mark.django_db
def test_anonymous_user_is_sent_to_login(client, job_creator):
    job = job_creator(scheduled_start=None)
    response = client.post(reverse(DETAILS_URL, args=[job.pk]), _payload())
    assert response.status_code == 302
    assert reverse("login") in response.url


@pytest.mark.django_db
def test_electrical_checklist_seeded_on_job_creation(job_creator):
    job = job_creator(scheduled_start=None)
    labels = list(job.tasks.values_list("label", flat=True))
    assert len(labels) == 6
    assert "Power isolated before work" in labels
    assert Job.objects.filter(pk=job.pk).exists()


@pytest.mark.django_db
def test_ac_section_renders_on_detail(owner_client, job_creator):
    ac_module = ServiceModule.objects.get(code="ac")
    job = job_creator(service_module=ac_module, scheduled_start=None)
    response = owner_client.get(reverse("jobs:detail", args=[job.pk]))
    assert response.status_code == 200
    assert b"Air conditioning details" in response.content
    assert b'name="tonnage"' in response.content
    assert b'name="cleaning_done"' in response.content
    assert b"Electrical details" not in response.content


@pytest.mark.django_db
def test_ac_extension_creates_and_updates(owner_client, job_creator):
    ac_module = ServiceModule.objects.get(code="ac")
    job = job_creator(service_module=ac_module, scheduled_start=None)

    response = owner_client.post(reverse(DETAILS_URL, args=[job.pk]), _ac_payload())
    assert response.status_code == 302
    info = ACJobInfo.objects.get(job=job)
    assert info.unit_type == "split"
    assert str(info.tonnage) == "1.50"
    assert info.cleaning_done is True
    assert AuditLog.objects.filter(entity_type="services_ac.ACJobInfo").count() == 1

    response = owner_client.post(
        reverse(DETAILS_URL, args=[job.pk]),
        _ac_payload(gas_type="R410A", cleaning_done=""),
    )
    assert response.status_code == 302
    assert ACJobInfo.objects.filter(job=job).count() == 1
    info.refresh_from_db()
    assert info.gas_type == "R410A"
    assert info.cleaning_done is False


@pytest.mark.django_db
def test_ac_extension_model_rejects_wrong_module(job_creator):
    job = job_creator(scheduled_start=None)
    info = ACJobInfo(job=job)
    with pytest.raises(ValidationError):
        info.full_clean()


@pytest.mark.django_db
def test_ac_checklist_seeded_on_job_creation(job_creator):
    ac_module = ServiceModule.objects.get(code="ac")
    job = job_creator(service_module=ac_module, scheduled_start=None)
    labels = list(job.tasks.values_list("label", flat=True))
    assert len(labels) == 8
    assert "Unit type and tonnage confirmed" in labels
    assert "Cooling test completed" in labels


@pytest.mark.django_db
def test_electrical_payload_never_writes_electrical_extension_on_ac_job(owner_client, job_creator):
    ac_module = ServiceModule.objects.get(code="ac")
    job = job_creator(service_module=ac_module, scheduled_start=None)
    response = owner_client.post(reverse(DETAILS_URL, args=[job.pk]), _payload())
    # The view binds the AC form to this POST, so unknown keys are ignored and
    # an empty AC form is valid — but no electrical extension may exist.
    assert response.status_code == 302
    assert not ElectricalJobInfo.objects.filter(job=job).exists()
    assert ACJobInfo.objects.filter(job=job).exists()
