"""Scheduling, capacity and overlap validation (BUSINESS_RULES.md BR-010–024)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta

from django.db import connection, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import ServiceCatalogItem, ServiceModule
from apps.core.models import BusinessSettings, Employee
from apps.jobs.models import Job
from apps.jobs.services.exceptions import SchedulingError, Violation

# Job.estimated_duration_minutes is constrained to 15..480 minutes.
MAX_JOB_DURATION_MINUTES = 480


@contextmanager
def booking_lock(day):
    """Serialize bookings for one business date.

    A single per-date advisory lock is stricter than per-technician locking but
    simpler and correct for this scale (DATABASE.md §13). It also protects the
    global daily-capacity counter from concurrent last-slot bookings.
    """
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [day.toordinal()])
        yield


def _local(dt: datetime) -> datetime:
    return timezone.localtime(dt)


def business_date(dt: datetime):
    return _local(dt).date()


def counted_jobs_on(day, *, exclude_job_id=None):
    from datetime import time

    day_start = timezone.make_aware(datetime.combine(day, time.min))
    day_end = day_start + timedelta(days=1)
    query = Job.objects.filter(
        status__in=Job.CAPACITY_STATUSES,
        scheduled_start__gte=day_start,
        scheduled_start__lt=day_end,
    )
    if exclude_job_id:
        query = query.exclude(pk=exclude_job_id)
    return query.count()


def capacity_used(day, *, exclude_job_id=None) -> int:
    return counted_jobs_on(day, exclude_job_id=exclude_job_id)


def capacity_remaining(settings: BusinessSettings, day) -> int:
    return max(settings.daily_job_limit - capacity_used(day), 0)


def overlapping_jobs(*, technician: Employee, start: datetime, end: datetime, exclude_job_id=None):
    if technician is None:
        return Job.objects.none()
    buffer = timedelta(minutes=BusinessSettings.get_solo().buffer_minutes)
    # Only jobs whose own window can still reach the candidate window need a
    # Python check. The widest allowed job is 480 minutes (model constraint),
    # so anything that starts earlier than this cannot overlap.
    horizon_start = start - buffer - timedelta(minutes=MAX_JOB_DURATION_MINUTES)
    horizon_end = end + buffer
    query = (
        Job.objects.filter(
            assigned_technician=technician,
            scheduled_start__isnull=False,
            scheduled_start__gte=horizon_start,
            scheduled_start__lt=horizon_end,
        )
        .exclude(status__in=[Job.Status.CANCELLED, Job.Status.NO_SHOW])
        .select_related("customer")
    )
    if exclude_job_id:
        query = query.exclude(pk=exclude_job_id)
    conflicts = []
    for other in query:
        other_start = other.scheduled_start
        other_end = other_start + timedelta(minutes=other.estimated_duration_minutes)
        if start < other_end + buffer and end + buffer > other_start:
            conflicts.append(other)
    return conflicts


def validate_schedule(
    *,
    scheduled_start: datetime | None,
    duration_minutes: int,
    technician: Employee | None,
    service_module: ServiceModule,
    catalog_item: ServiceCatalogItem | None = None,
    job: Job | None = None,
    is_owner: bool = False,
    backdate_reason: str = "",
    now: datetime | None = None,
) -> list[Violation]:
    """Return every scheduling violation for the candidate schedule.

    Capacity and working-hours violations are always reported; callers decide
    whether an authorized override applies (BR-013). Overlap and past-date are
    handled according to their own rules.
    """
    now = now or timezone.now()
    violations: list[Violation] = []
    settings = BusinessSettings.get_solo()

    if job is None and not service_module.is_enabled:
        violations.append(Violation("module_disabled", _("This service module is disabled.")))

    if catalog_item is not None:
        if catalog_item.module_id != service_module.id:
            violations.append(
                Violation(
                    "catalog_module_mismatch",
                    _("The catalog item does not belong to the selected module."),
                )
            )
        if job is None and not catalog_item.is_active:
            violations.append(
                Violation("catalog_inactive", _("The selected catalog item is inactive."))
            )

    if not (15 <= int(duration_minutes) <= 480):
        violations.append(
            Violation("duration", _("Estimated duration must be between 15 and 480 minutes."))
        )

    if scheduled_start is None:
        return violations

    start = scheduled_start
    end = start + timedelta(minutes=int(duration_minutes))
    local_start = _local(start)
    local_end = _local(end)

    if start < now:
        if not (is_owner and backdate_reason.strip()):
            violations.append(
                Violation("past", _("The schedule cannot be in the past without an owner reason."))
            )

    if local_end.date() != local_start.date():
        violations.append(Violation("midnight", _("A job cannot cross midnight.")))
    else:
        start_time = local_start.time()
        end_time = local_end.time()
        if start_time < settings.working_hours_start or end_time > settings.working_hours_end:
            violations.append(
                Violation(
                    "hours",
                    _("The schedule is outside working hours; an owner override is required."),
                )
            )

    used = counted_jobs_on(business_date(start), exclude_job_id=getattr(job, "pk", None))
    if used >= settings.daily_job_limit:
        violations.append(
            Violation(
                "capacity",
                _("The daily job limit is reached. Only the owner can override with a reason."),
            )
        )

    if technician is not None:
        if not technician.is_active or not technician.can_be_assigned_jobs:
            violations.append(
                Violation("technician_inactive", _("The technician cannot be assigned new jobs."))
            )
        conflicts = overlapping_jobs(
            technician=technician,
            start=start,
            end=end,
            exclude_job_id=getattr(job, "pk", None),
        )
        if conflicts:
            first = conflicts[0]
            violations.append(
                Violation(
                    "overlap",
                    _(
                        "This technician already has a job at that time "
                        "(buffer %(buffer)s min): %(job)s."
                    )
                    % {"buffer": settings.buffer_minutes, "job": first.job_number},
                )
            )

    return violations


def raise_for_violations(violations: list[Violation]) -> None:
    if violations:
        raise SchedulingError(violations)


def override_allowed(violations: list[Violation]) -> bool:
    """Only capacity and working-hours may be overridden; overlap never is."""
    return all(violation.code in {"capacity", "hours"} for violation in violations)
