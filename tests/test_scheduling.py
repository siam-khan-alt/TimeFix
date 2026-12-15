from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import close_old_connections, connection
from django.utils import timezone

from apps.core.models import AuditLog

from .conftest import aware, tomorrow

pytestmark = pytest.mark.django_db


def test_capacity_blocks_the_third_job(settings_obj, job_creator):
    settings_obj.daily_job_limit = 2
    settings_obj.save()
    job_creator(scheduled_start=tomorrow(10))
    job_creator(scheduled_start=tomorrow(13))

    from apps.jobs.services.exceptions import SchedulingError

    with pytest.raises(SchedulingError) as error:
        job_creator(scheduled_start=tomorrow(16))
    assert error.value.codes == {"capacity"}


def test_owner_can_override_capacity_with_reason(settings_obj, job_creator):
    settings_obj.daily_job_limit = 1
    settings_obj.save()
    job_creator(scheduled_start=tomorrow(10))
    job = job_creator(
        scheduled_start=tomorrow(13),
        allow_override=True,
        override_reason="Emergency customer",
    )
    assert job.schedule_override is True
    assert job.schedule_override_reason == "Emergency customer"
    assert AuditLog.objects.filter(action=AuditLog.Action.OVERRIDE, entity_id=str(job.pk)).exists()


def test_override_without_reason_is_rejected(settings_obj, job_creator):
    from apps.jobs.services.exceptions import SchedulingError

    settings_obj.daily_job_limit = 1
    settings_obj.save()
    job_creator(scheduled_start=tomorrow(10))
    with pytest.raises(SchedulingError):
        job_creator(scheduled_start=tomorrow(13), allow_override=True, override_reason="")


def test_working_hours_are_enforced(settings_obj, job_creator):
    from apps.jobs.services.exceptions import SchedulingError

    with pytest.raises(SchedulingError) as error:
        job_creator(scheduled_start=tomorrow(21), duration_minutes=60)
    assert "hours" in error.value.codes

    job = job_creator(
        scheduled_start=tomorrow(21),
        duration_minutes=60,
        allow_override=True,
        override_reason="Late emergency call",
    )
    assert job.schedule_override is True


def test_midnight_crossing_is_blocked(job_creator):
    from apps.jobs.services.exceptions import SchedulingError

    with pytest.raises(SchedulingError) as error:
        job_creator(scheduled_start=tomorrow(23), duration_minutes=120)
    assert "midnight" in error.value.codes


def test_technician_overlap_and_buffer_are_enforced(settings_obj, job_creator, technician):
    from apps.jobs.services.exceptions import SchedulingError

    job_creator(scheduled_start=tomorrow(10), technician=technician)
    # Starts before the previous job ends.
    with pytest.raises(SchedulingError) as error:
        job_creator(scheduled_start=tomorrow(11), technician=technician)
    assert "overlap" in error.value.codes

    # Exactly at the end plus buffer is allowed.
    job_creator(scheduled_start=tomorrow(12, 30), technician=technician)


def test_overlap_can_never_be_overridden(settings_obj, job_creator, technician):
    from apps.jobs.services.exceptions import SchedulingError

    settings_obj.daily_job_limit = 10
    settings_obj.save()
    job_creator(scheduled_start=tomorrow(10), technician=technician)
    with pytest.raises(SchedulingError) as error:
        job_creator(
            scheduled_start=tomorrow(10, 30),
            technician=technician,
            allow_override=True,
            override_reason="Owner says squeeze it in",
        )
    assert error.value.codes == {"overlap"}


def test_overlap_scan_only_inspects_nearby_jobs(settings_obj, job_creator, technician):
    """The bounded query must still find every real overlap and nothing else."""
    from apps.jobs.models import Job
    from apps.jobs.services.scheduling import overlapping_jobs

    candidate_start = tomorrow(10)
    candidate_end = candidate_start + timedelta(minutes=120)

    nearby = job_creator(scheduled_start=None, technician=technician)
    long_before = job_creator(scheduled_start=None, technician=technician)
    distant = job_creator(scheduled_start=None, technician=technician)
    far_past = job_creator(scheduled_start=None, technician=technician)

    Job.objects.filter(pk=nearby.pk).update(
        scheduled_start=candidate_start + timedelta(minutes=30),
        estimated_duration_minutes=120,
    )
    # Starts seven hours earlier but lasts the maximum 480 minutes, so it still
    # ends inside the candidate window.
    Job.objects.filter(pk=long_before.pk).update(
        scheduled_start=candidate_start - timedelta(hours=7),
        estimated_duration_minutes=480,
    )
    Job.objects.filter(pk=distant.pk).update(
        scheduled_start=candidate_start + timedelta(days=10),
        estimated_duration_minutes=120,
    )
    Job.objects.filter(pk=far_past.pk).update(
        scheduled_start=candidate_start - timedelta(days=2),
        estimated_duration_minutes=120,
    )

    conflicts = overlapping_jobs(
        technician=technician, start=candidate_start, end=candidate_end
    )

    assert {job.pk for job in conflicts} == {nearby.pk, long_before.pk}


def test_past_date_needs_owner_reason(job_creator):
    from apps.jobs.services.exceptions import SchedulingError

    yesterday = timezone.localdate() - timedelta(days=1)
    with pytest.raises(SchedulingError) as error:
        job_creator(scheduled_start=aware(yesterday))
    assert "past" in error.value.codes

    job = job_creator(
        scheduled_start=aware(yesterday),
        backdate_reason="Recorded yesterday's walk-in",
    )
    assert job.pk


def test_duration_bounds(job_creator):
    from apps.jobs.services.exceptions import SchedulingError

    with pytest.raises(SchedulingError) as error:
        job_creator(duration_minutes=10)
    assert "duration" in error.value.codes


def test_disabled_module_blocks_new_jobs(service_module, job_creator):
    from apps.jobs.services.exceptions import WorkflowError

    service_module.is_enabled = False
    service_module.save()
    with pytest.raises(WorkflowError):
        job_creator(service_module=service_module)


def test_reschedule_increments_count_and_records_history(job_creator, owner):
    from apps.jobs.models import JobHistory

    job = job_creator(scheduled_start=tomorrow(10))
    from apps.jobs.services.jobs import reschedule_job

    reschedule_job(
        job,
        actor=owner,
        scheduled_start=tomorrow(14),
        duration_minutes=90,
        technician=None,
        reason="Customer asked for the afternoon",
    )
    job.refresh_from_db()
    assert job.reschedule_count == 1
    assert job.last_reschedule_reason == "Customer asked for the afternoon"
    assert job.scheduled_start == tomorrow(14)
    assert job.estimated_duration_minutes == 90
    assert JobHistory.objects.filter(job=job, event_type=JobHistory.EventType.RESCHEDULED).exists()


def test_reschedule_requires_reason_and_owner(job_creator, technician_user):
    from django.core.exceptions import PermissionDenied

    from apps.jobs.services.exceptions import WorkflowError
    from apps.jobs.services.jobs import reschedule_job

    job = job_creator(scheduled_start=tomorrow(10))
    with pytest.raises(WorkflowError):
        reschedule_job(
            job,
            actor=job.created_by,
            scheduled_start=tomorrow(14),
            duration_minutes=120,
            technician=None,
            reason="",
        )
    with pytest.raises(PermissionDenied):
        reschedule_job(
            job,
            actor=technician_user,
            scheduled_start=tomorrow(14),
            duration_minutes=120,
            technician=None,
            reason="Tech wants to move it",
        )


def test_reschedule_rejects_terminal_job(job_creator, owner):
    from apps.jobs.services.exceptions import WorkflowError
    from apps.jobs.services.jobs import reschedule_job

    job = job_creator(scheduled_start=tomorrow(10))
    job.status = "cancelled"
    job.save(update_fields=["status"])
    with pytest.raises(WorkflowError):
        reschedule_job(
            job,
            actor=owner,
            scheduled_start=tomorrow(14),
            duration_minutes=120,
            technician=None,
            reason="Move",
        )


def test_cancelled_job_frees_capacity(settings_obj, job_creator, owner):
    from apps.jobs.models import Job
    from apps.jobs.services.lifecycle import transition_job

    settings_obj.daily_job_limit = 2
    settings_obj.save()
    first = job_creator(scheduled_start=tomorrow(10))
    transition_job(first, "cancel", actor=owner, reason="Customer cancelled")
    assert first.status == Job.Status.CANCELLED
    job_creator(scheduled_start=tomorrow(10))
    job_creator(scheduled_start=tomorrow(13))


@pytest.mark.django_db(transaction=True)
def test_concurrent_bookings_cannot_double_book_capacity(settings_obj, customer, address, owner):
    from apps.catalog.models import ServiceModule
    from apps.jobs.services.exceptions import SchedulingError
    from apps.jobs.services.jobs import create_job

    settings_obj.daily_job_limit = 1
    settings_obj.save()
    module = ServiceModule.objects.get(code="electrical")
    barrier = threading.Barrier(2)
    results: list[str] = []

    def book():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            create_job(
                customer=customer,
                service_module=module,
                problem_description="Concurrent booking",
                actor=owner,
                service_address=address,
                scheduled_start=tomorrow(10),
                duration_minutes=120,
            )
            results.append("created")
        except SchedulingError:
            results.append("blocked")
        finally:
            connection.close()
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(book) for _index in range(2)]
        for future in futures:
            future.result(timeout=30)

    assert sorted(results) == ["blocked", "created"]
