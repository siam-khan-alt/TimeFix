"""Job status workflow (JOB_WORKFLOW.md §3–4, BR-101–112)."""

from __future__ import annotations

from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core import hooks
from apps.core.models import AuditLog, BusinessSettings
from apps.core.permissions import is_owner
from apps.core.services.audit import record_audit
from apps.jobs.models import Job, JobHistory
from apps.jobs.services.exceptions import WorkflowError
from apps.jobs.services.scheduling import business_date, raise_for_violations, validate_schedule

TRANSITIONS: dict[str, dict[str, str]] = {
    Job.Status.REQUESTED: {
        "confirm": Job.Status.CONFIRMED,
        "cancel": Job.Status.CANCELLED,
    },
    Job.Status.CONFIRMED: {
        "en_route": Job.Status.EN_ROUTE,
        "arrived": Job.Status.ARRIVED,
        "start": Job.Status.IN_PROGRESS,
        "complete": Job.Status.COMPLETED,
        "cancel": Job.Status.CANCELLED,
        "no_show": Job.Status.NO_SHOW,
    },
    Job.Status.EN_ROUTE: {
        "arrived": Job.Status.ARRIVED,
        "complete": Job.Status.COMPLETED,
        "cancel": Job.Status.CANCELLED,
        "no_show": Job.Status.NO_SHOW,
    },
    Job.Status.ARRIVED: {
        "start": Job.Status.IN_PROGRESS,
        "complete": Job.Status.COMPLETED,
        "cancel": Job.Status.CANCELLED,
        "no_show": Job.Status.NO_SHOW,
    },
    Job.Status.IN_PROGRESS: {
        "complete": Job.Status.COMPLETED,
        "cancel": Job.Status.CANCELLED,
    },
}

OWNER_ONLY_ACTIONS = {"confirm", "cancel", "no_show"}
TECHNICIAN_ACTIONS = {"en_route", "arrived", "start", "complete"}


def can_technician_act(job: Job, user) -> bool:
    return bool(
        getattr(user, "employee", None)
        and job.assigned_technician_id == getattr(user.employee, "pk", None)
    )


def _authorize(job: Job, action: str, actor) -> None:
    if is_owner(actor):
        return
    if action in OWNER_ONLY_ACTIONS:
        raise PermissionDenied
    if action in TECHNICIAN_ACTIONS and can_technician_act(job, actor):
        return
    raise PermissionDenied


def _delay_needs_reason(job: Job, now) -> bool:
    if not job.scheduled_start:
        return False
    settings = BusinessSettings.get_solo()
    delay = now - job.scheduled_start
    return delay > timedelta(minutes=settings.arrival_grace_minutes)


def transition_job(
    job: Job,
    action: str,
    *,
    actor,
    reason: str = "",
    delay_reason: str = "",
    correction_reason: str = "",
    work_performed: str | None = None,
    now=None,
    request=None,
) -> Job:
    now = now or timezone.now()
    _authorize(job, action, actor)

    if job.status == Job.Status.COMPLETED and action == "complete":
        return job  # idempotent double-submit

    if job.status in {Job.Status.COMPLETED, Job.Status.CANCELLED, Job.Status.NO_SHOW}:
        raise WorkflowError(_("This job is closed and cannot change status."))

    target = TRANSITIONS.get(job.status, {}).get(action)
    if target is None:
        raise WorkflowError(_("That status change is not allowed from the current status."))

    if action == "complete":
        if job.status != Job.Status.IN_PROGRESS:
            if not (is_owner(actor) and correction_reason.strip()):
                raise WorkflowError(
                    _(
                        "Normal completion starts from 'in progress'. "
                        "An owner correction reason is required."
                    )
                )
        text = (work_performed if work_performed is not None else job.work_performed).strip()
        if not text and not (job.is_warranty and is_owner(actor) and correction_reason.strip()):
            raise WorkflowError(_("Work performed is required before completing the job."))
        if job.started_at is None:
            if not (is_owner(actor) and correction_reason.strip()):
                raise WorkflowError(
                    _("Start time is missing. An owner correction reason is required.")
                )
            job.started_at = now
            job.arrival_at = job.arrival_at or job.started_at
        if now < job.started_at:
            raise WorkflowError(_("Completion time cannot be before the start time."))
        job.work_performed = text
        job.completed_at = now
        if job.warranty_days:
            job.warranty_ends_on = timezone.localdate(now) + timedelta(days=job.warranty_days)
        settings = BusinessSettings.get_solo()
        job.follow_up_date = timezone.localdate(now) + timedelta(
            days=settings.follow_up_default_days
        )

    if action in {"arrived", "start"}:
        late = _delay_needs_reason(job, now)
        if late and not delay_reason.strip():
            raise WorkflowError(
                _("Arrival is beyond the grace period; a delay reason is required.")
            )
        job.delay_reason = delay_reason.strip() or job.delay_reason
        if action == "arrived":
            job.arrival_at = now
        else:
            job.arrival_at = job.arrival_at or now
            job.started_at = now

    if action in {"cancel", "no_show"}:
        if not reason.strip():
            raise WorkflowError(_("A reason is required to cancel or mark a no-show."))
        job.cancellation_reason = reason.strip()
        job.cancelled_by = actor if getattr(actor, "is_authenticated", False) else None
        if action == "cancel":
            job.cancelled_at = now
        else:
            job.no_show_at = now

    if action == "confirm":
        if job.scheduled_start is None:
            raise WorkflowError(_("A confirmed job needs a scheduled start."))
        violations = validate_schedule(
            scheduled_start=job.scheduled_start,
            duration_minutes=job.estimated_duration_minutes,
            technician=job.assigned_technician,
            service_module=job.service_module,
            catalog_item=job.catalog_item,
            job=job,
            is_owner=is_owner(actor),
            backdate_reason=("Owner confirmed a backdated request." if is_owner(actor) else ""),
        )
        if is_owner(actor) and job.schedule_override:
            violations = [v for v in violations if v.code not in {"capacity", "hours"}]
        raise_for_violations(violations)

    from_status = job.status
    job.status = target
    update_fields = [
        "status",
        "updated_at",
        "arrival_at",
        "started_at",
        "completed_at",
        "cancellation_reason",
        "cancelled_by",
        "cancelled_at",
        "no_show_at",
        "delay_reason",
        "work_performed",
        "warranty_ends_on",
        "follow_up_date",
    ]
    with transaction.atomic():
        job.save(update_fields=update_fields)
        JobHistory.objects.create(
            job=job,
            event_type=JobHistory.EventType.STATUS_CHANGE,
            from_status=from_status,
            to_status=target,
            changed_by=actor if getattr(actor, "is_authenticated", False) else None,
            reason=reason.strip() or delay_reason.strip() or correction_reason.strip(),
            details={
                "action": action,
                "delay_reason": delay_reason,
                "correction_reason": correction_reason,
            },
        )
        if correction_reason.strip():
            JobHistory.objects.create(
                job=job,
                event_type=JobHistory.EventType.COMPLETION_CORRECTED,
                from_status=from_status,
                to_status=target,
                changed_by=actor,
                reason=correction_reason,
            )
        record_audit(
            action=AuditLog.Action.STATUS_CHANGE,
            entity_type="jobs.Job",
            entity_id=job.pk,
            actor=actor,
            before={"status": from_status},
            after={"status": target, "reason": reason or correction_reason},
            reason=reason or correction_reason,
            request=request,
        )
    if target == Job.Status.COMPLETED:
        hooks.run("job_completed", job=job, actor=actor, request=request)
    return job


def job_is_late(job: Job, now=None) -> bool:
    now = now or timezone.now()
    if not job.scheduled_start or job.arrival_at:
        return False
    if job.status not in {Job.Status.CONFIRMED, Job.Status.EN_ROUTE}:
        return False
    settings = BusinessSettings.get_solo()
    return now > job.scheduled_start + timedelta(minutes=settings.arrival_grace_minutes)


def local_day_bounds(day):
    from datetime import datetime, time

    start = timezone.make_aware(datetime.combine(day, time.min))
    return start, start + timedelta(days=1)


def today_jobs(now=None):
    now = now or timezone.now()
    start, end = local_day_bounds(business_date(now))
    return Job.objects.filter(scheduled_start__gte=start, scheduled_start__lt=end)
