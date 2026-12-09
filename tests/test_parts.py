from __future__ import annotations

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.models import AuditLog
from apps.jobs.models import Job, JobHistory, JobPart
from apps.jobs.services.exceptions import WorkflowError
from apps.jobs.services.jobs import add_part, add_task, toggle_task

from .conftest import tomorrow

pytestmark = pytest.mark.django_db


def test_customer_purchased_part_has_no_financial_values(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    part = add_part(
        job,
        actor=owner,
        part_name="Fan capacitor",
        quantity=1,
        purchaser=JobPart.Purchaser.CUSTOMER,
        estimated_unit_price="400.00",
        actual_unit_price="450.00",
        customer_unit_price="500.00",
    )
    part.refresh_from_db()
    assert part.actual_unit_price is None
    assert part.customer_unit_price is None
    assert part.estimated_unit_price == 400
    assert AuditLog.objects.filter(entity_type="jobs.JobPart", entity_id=str(part.pk)).exists()


def test_business_purchased_part_keeps_prices(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    part = add_part(
        job,
        actor=owner,
        part_name="Compressor",
        quantity="2.00",
        purchaser=JobPart.Purchaser.BUSINESS,
        actual_unit_price="3000.00",
        customer_unit_price="3600.00",
    )
    part.refresh_from_db()
    assert part.actual_unit_price == 3000
    assert part.customer_unit_price == 3600


def test_part_quantity_must_be_positive(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    with pytest.raises(ValidationError):
        add_part(
            job,
            actor=owner,
            part_name="Zero qty",
            quantity=0,
            purchaser=JobPart.Purchaser.BUSINESS,
        )


def test_parts_cannot_be_added_to_a_closed_job(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    job.status = Job.Status.CANCELLED
    job.save(update_fields=["status"])
    with pytest.raises(WorkflowError):
        add_part(
            job,
            actor=owner,
            part_name="Anything",
            quantity=1,
            purchaser=JobPart.Purchaser.BUSINESS,
        )


def test_completed_job_part_needs_owner(job_creator, owner, technician, technician_user):
    job = job_creator(scheduled_start=tomorrow(10), technician=technician)
    job.status = Job.Status.COMPLETED
    job.save(update_fields=["status"])
    with pytest.raises(PermissionDenied):
        add_part(
            job,
            actor=technician_user,
            part_name="Correction",
            quantity=1,
            purchaser=JobPart.Purchaser.BUSINESS,
        )
    native = add_part(
        job,
        actor=owner,
        part_name="Correction",
        quantity=1,
        purchaser=JobPart.Purchaser.BUSINESS,
    )
    assert native.pk


def test_tasks_can_be_added_and_toggled(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    task = add_task(job, actor=owner, label="Check wiring")
    assert task.is_done is False
    toggle_task(task, actor=owner)
    task.refresh_from_db()
    assert task.is_done is True
    assert task.done_at is not None
    assert AuditLog.objects.filter(entity_type="jobs.JobTask").count() == 2


def test_job_history_is_append_only(job_creator):
    job = job_creator(scheduled_start=tomorrow(10))
    event = JobHistory.objects.filter(job=job).first()
    event.reason = "changed"
    with pytest.raises(ValueError):
        event.save()
    with pytest.raises(ValueError):
        event.delete()
