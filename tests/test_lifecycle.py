from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from apps.core.models import Employee
from apps.jobs.models import Job, JobHistory
from apps.jobs.services.exceptions import WorkflowError
from apps.jobs.services.lifecycle import job_is_late, transition_job

from .conftest import tomorrow

pytestmark = pytest.mark.django_db


def test_confirm_requires_a_schedule(job_creator, owner):
    job = job_creator(scheduled_start=None, status=Job.Status.REQUESTED)
    with pytest.raises(WorkflowError):
        transition_job(job, "confirm", actor=owner)


def test_confirm_validates_and_records_history(job_creator, owner):
    job = job_creator(status=Job.Status.REQUESTED, scheduled_start=tomorrow(10))
    transition_job(job, "confirm", actor=owner)
    job.refresh_from_db()
    assert job.status == Job.Status.CONFIRMED
    event = JobHistory.objects.filter(
        job=job, event_type=JobHistory.EventType.STATUS_CHANGE
    ).latest("id")
    assert event.from_status == Job.Status.REQUESTED
    assert event.to_status == Job.Status.CONFIRMED
    assert event.changed_by == owner


def test_technician_cannot_confirm_or_cancel(job_creator, technician_user, technician):
    job = job_creator(status=Job.Status.REQUESTED, scheduled_start=tomorrow(10))
    with pytest.raises(PermissionDenied):
        transition_job(job, "confirm", actor=technician_user)
    job.status = Job.Status.CONFIRMED
    job.save(update_fields=["status"])
    with pytest.raises(PermissionDenied):
        transition_job(job, "cancel", actor=technician_user, reason="No access")


def test_technician_can_advance_own_job(job_creator, technician, technician_user):
    job = job_creator(scheduled_start=tomorrow(10), technician=technician)
    start = tomorrow(10)
    transition_job(job, "en_route", actor=technician_user)
    transition_job(job, "arrived", actor=technician_user, now=start)
    transition_job(job, "start", actor=technician_user, now=start)
    transition_job(
        job,
        "complete",
        actor=technician_user,
        work_performed="Replaced the fan capacitor",
        now=start + timedelta(minutes=60),
    )
    job.refresh_from_db()
    assert job.status == Job.Status.COMPLETED
    assert job.completed_at is not None
    assert job.work_performed == "Replaced the fan capacitor"
    assert job.follow_up_date is not None


def test_technician_cannot_advance_someone_elses_job(job_creator, technician, technician_user):
    other = Employee.objects.create(full_name="Tech Two", can_be_assigned_jobs=True)
    job = job_creator(scheduled_start=tomorrow(10), technician=other)
    with pytest.raises(PermissionDenied):
        transition_job(job, "en_route", actor=technician_user)


def test_delay_beyond_grace_needs_a_reason(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    late = tomorrow(10) + timedelta(minutes=20)
    with pytest.raises(WorkflowError):
        transition_job(job, "arrived", actor=owner, now=late)
    transition_job(job, "arrived", actor=owner, now=late, delay_reason="Traffic")
    job.refresh_from_db()
    assert job.delay_reason == "Traffic"


def test_owner_can_complete_directly_with_a_correction_reason(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    with pytest.raises(WorkflowError):
        transition_job(
            job,
            "complete",
            actor=owner,
            work_performed="Fixed it",
        )
    transition_job(
        job,
        "complete",
        actor=owner,
        work_performed="Fixed it",
        correction_reason="Phone-recorded completion",
    )
    job.refresh_from_db()
    assert job.status == Job.Status.COMPLETED
    assert job.started_at is not None
    assert JobHistory.objects.filter(
        job=job, event_type=JobHistory.EventType.COMPLETION_CORRECTED
    ).exists()


def test_completion_requires_work_performed(job_creator, technician, technician_user):
    job = job_creator(scheduled_start=tomorrow(10), technician=technician)
    transition_job(job, "start", actor=technician_user, now=tomorrow(10))
    with pytest.raises(WorkflowError):
        transition_job(job, "complete", actor=technician_user, work_performed="  ")


def test_cancel_requires_reason_and_is_terminal(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    with pytest.raises(WorkflowError):
        transition_job(job, "cancel", actor=owner, reason=" ")
    transition_job(job, "cancel", actor=owner, reason="Customer cancelled")
    job.refresh_from_db()
    assert job.status == Job.Status.CANCELLED
    assert job.cancellation_reason == "Customer cancelled"
    assert job.cancelled_by == owner
    with pytest.raises(WorkflowError):
        transition_job(job, "complete", actor=owner, work_performed="Too late")


def test_no_show_requires_reason(job_creator, owner):
    job = job_creator(scheduled_start=tomorrow(10))
    with pytest.raises(WorkflowError):
        transition_job(job, "no_show", actor=owner, reason="")
    transition_job(job, "no_show", actor=owner, reason="Nobody home")
    job.refresh_from_db()
    assert job.status == Job.Status.NO_SHOW
    assert job.no_show_at is not None


def test_double_complete_is_idempotent(job_creator, technician, technician_user):
    job = job_creator(scheduled_start=tomorrow(10), technician=technician)
    transition_job(job, "start", actor=technician_user, now=tomorrow(10))
    transition_job(job, "complete", actor=technician_user, work_performed="Done", now=tomorrow(11))
    again = transition_job(
        job, "complete", actor=technician_user, work_performed="Done", now=tomorrow(12)
    )
    assert again.status == Job.Status.COMPLETED
    assert (
        JobHistory.objects.filter(
            job=job, event_type=JobHistory.EventType.STATUS_CHANGE, to_status="completed"
        ).count()
        == 1
    )


def test_invalid_transition_is_rejected(job_creator, owner):
    job = job_creator(status=Job.Status.REQUESTED, scheduled_start=tomorrow(10))
    with pytest.raises(WorkflowError):
        transition_job(job, "en_route", actor=owner)


def test_job_is_late_uses_grace_period(settings_obj, job_creator):
    settings_obj.arrival_grace_minutes = 15
    settings_obj.save()
    job = job_creator(scheduled_start=tomorrow(10))
    assert job_is_late(job, now=tomorrow(10) + timedelta(minutes=10)) is False
    assert job_is_late(job, now=tomorrow(10) + timedelta(minutes=20)) is True


def test_completion_sets_warranty_end(job_creator, catalog_item, technician, technician_user):
    job = job_creator(
        scheduled_start=tomorrow(10),
        technician=technician,
        catalog_item=catalog_item,
    )
    transition_job(job, "start", actor=technician_user, now=tomorrow(10))
    transition_job(job, "complete", actor=technician_user, work_performed="Fixed", now=tomorrow(11))
    job.refresh_from_db()
    assert job.warranty_days == 30
    assert job.warranty_ends_on == timezone.localdate(tomorrow(11)) + timedelta(days=30)


def test_expired_warranty_visit_needs_note(job_creator, owner, customer):
    original = job_creator(scheduled_start=tomorrow(10))
    original.status = Job.Status.COMPLETED
    original.warranty_ends_on = timezone.localdate() - timedelta(days=1)
    original.save(update_fields=["status", "warranty_ends_on"])

    with pytest.raises(WorkflowError):
        job_creator(
            is_warranty=True,
            warranty_of_job=original,
            scheduled_start=tomorrow(14),
        )

    job = job_creator(
        is_warranty=True,
        warranty_of_job=original,
        warranty_note="Goodwill repair approved by owner",
        scheduled_start=tomorrow(14),
    )
    assert job.is_warranty is True
