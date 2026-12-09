"""Job creation, editing, reschedule and part/task services."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import ServiceCatalogItem, ServiceModule
from apps.core.models import AuditLog, BusinessSettings, Employee
from apps.core.permissions import is_owner
from apps.core.services.audit import record_audit, snapshot
from apps.customers.models import Customer, CustomerAddress
from apps.jobs.models import Job, JobHistory, JobPart, JobTask
from apps.jobs.services import scheduling
from apps.jobs.services.exceptions import SchedulingError, WorkflowError


def _resolve_address(customer: Customer, address: CustomerAddress | None) -> CustomerAddress:
    if address is None:
        address = customer.primary_address
    if address is None:
        raise WorkflowError(_("A service address is required to create a job."))
    if address.customer_id != customer.id or not address.is_active:
        raise WorkflowError(_("The service address does not belong to this customer."))
    return address


def _check_warranty(
    *,
    customer: Customer,
    is_warranty: bool,
    warranty_of_job: Job | None,
    warranty_note: str,
) -> None:
    if not is_warranty:
        return
    if warranty_of_job is None:
        raise WorkflowError(_("A warranty visit must reference the earlier job."))
    if warranty_of_job.customer_id != customer.id:
        raise WorkflowError(_("The warranty job belongs to a different customer."))
    if warranty_of_job.status != Job.Status.COMPLETED:
        raise WorkflowError(_("The original job must be completed before a warranty visit."))
    if (
        warranty_of_job.warranty_ends_on
        and warranty_of_job.warranty_ends_on < timezone.localdate()
        and not warranty_note.strip()
    ):
        raise WorkflowError(
            _("The original warranty has expired; an owner note is required to continue.")
        )


def create_job(
    *,
    customer: Customer,
    service_module: ServiceModule,
    problem_description: str,
    actor,
    catalog_item: ServiceCatalogItem | None = None,
    service_address: CustomerAddress | None = None,
    scheduled_start=None,
    duration_minutes: int | None = None,
    technician: Employee | None = None,
    status: str | None = None,
    source: str = Job.Source.PHONE,
    priority: str = Job.Priority.NORMAL,
    labor_charge=None,
    other_charge=0,
    discount_amount=0,
    is_warranty: bool = False,
    warranty_of_job: Job | None = None,
    warranty_note: str = "",
    internal_notes: str = "",
    customer_visible_notes: str = "",
    allow_override: bool = False,
    override_reason: str = "",
    backdate_reason: str = "",
    request=None,
) -> Job:
    if not customer.is_active:
        raise WorkflowError(_("Archived customers cannot receive new jobs."))
    if not problem_description.strip():
        raise WorkflowError(_("Describe the problem before saving the job."))
    if not service_module.is_enabled:
        raise WorkflowError(_("This service module is disabled."))

    settings = BusinessSettings.get_solo()
    if duration_minutes is None:
        duration_minutes = (
            catalog_item.default_duration_minutes
            if catalog_item
            else settings.default_job_duration_minutes
        )
    if labor_charge is None and catalog_item is not None:
        labor_charge = catalog_item.default_labor_charge
    if labor_charge is None:
        labor_charge = 0
    warranty_days = catalog_item.default_warranty_days if catalog_item else None

    if status is None:
        status = Job.Status.CONFIRMED if scheduled_start else Job.Status.REQUESTED
    if status == Job.Status.CONFIRMED and scheduled_start is None:
        raise WorkflowError(_("A confirmed job needs a scheduled start."))

    _check_warranty(
        customer=customer,
        is_warranty=is_warranty,
        warranty_of_job=warranty_of_job,
        warranty_note=warranty_note,
    )
    address = _resolve_address(customer, service_address)

    with transaction.atomic():
        lock = (
            scheduling.booking_lock(scheduling.business_date(scheduled_start))
            if scheduled_start
            else _null_context()
        )
        with lock:
            violations: list = []
            used_override = False
            if scheduled_start is not None:
                violations = scheduling.validate_schedule(
                    scheduled_start=scheduled_start,
                    duration_minutes=duration_minutes,
                    technician=technician,
                    service_module=service_module,
                    catalog_item=catalog_item,
                    is_owner=is_owner(actor),
                    backdate_reason=backdate_reason,
                )
                if violations:
                    override_codes = {"capacity", "hours"}
                    can_override = (
                        allow_override
                        and is_owner(actor)
                        and override_reason.strip()
                        and {v.code for v in violations} <= override_codes
                    )
                    if not can_override:
                        raise SchedulingError(violations)
                    used_override = True
            elif catalog_item is not None and catalog_item.module_id != service_module.id:
                raise WorkflowError(_("The catalog item does not belong to the selected module."))

            job = Job.objects.create(
                customer=customer,
                service_address=address,
                address_snapshot=address.full_address(),
                service_module=service_module,
                catalog_item=catalog_item,
                problem_description=problem_description.strip(),
                source=source,
                priority=priority,
                status=status,
                scheduled_start=scheduled_start,
                estimated_duration_minutes=duration_minutes,
                assigned_technician=technician,
                is_warranty=is_warranty,
                warranty_of_job=warranty_of_job,
                labor_charge=labor_charge,
                other_charge=other_charge,
                discount_amount=discount_amount,
                warranty_days=warranty_days,
                internal_notes=internal_notes,
                customer_visible_notes=customer_visible_notes,
                schedule_override=used_override,
                schedule_override_reason=override_reason if used_override else "",
                created_by=actor if getattr(actor, "is_authenticated", False) else None,
            )
            JobHistory.objects.create(
                job=job,
                event_type=JobHistory.EventType.CREATED,
                to_status=job.status,
                changed_by=job.created_by,
                details={
                    "scheduled_start": job.scheduled_start.isoformat()
                    if job.scheduled_start
                    else None,
                    "duration_minutes": job.estimated_duration_minutes,
                    "technician_id": technician.pk if technician else None,
                    "backdate_reason": backdate_reason,
                },
                reason=backdate_reason,
            )
            if used_override:
                JobHistory.objects.create(
                    job=job,
                    event_type=JobHistory.EventType.SCHEDULE_OVERRIDE,
                    changed_by=job.created_by,
                    reason=override_reason,
                    details={"violations": [v.code for v in violations]},
                )
            _add_module_checklist(job, service_module.code)
            record_audit(
                action=AuditLog.Action.CREATE,
                entity_type="jobs.Job",
                entity_id=job.pk,
                actor=actor,
                after=snapshot(job, ["job_number", "status", "scheduled_start", "customer_id"]),
                request=request,
            )
            if used_override:
                record_audit(
                    action=AuditLog.Action.OVERRIDE,
                    entity_type="jobs.Job",
                    entity_id=job.pk,
                    actor=actor,
                    reason=override_reason,
                    after={"violations": [v.code for v in violations]},
                    request=request,
                )
    return job


def reschedule_job(
    job: Job,
    *,
    actor,
    scheduled_start,
    duration_minutes: int,
    technician: Employee | None,
    reason: str,
    allow_override: bool = False,
    override_reason: str = "",
    backdate_reason: str = "",
    request=None,
) -> Job:
    if job.status not in {Job.Status.REQUESTED, Job.Status.CONFIRMED}:
        raise WorkflowError(_("Only requested or confirmed jobs can be rescheduled."))
    if not reason.strip():
        raise WorkflowError(_("A reschedule reason is required."))
    if not is_owner(actor):
        raise PermissionDenied

    old_start = job.scheduled_start
    old_duration = job.estimated_duration_minutes
    old_technician_id = job.assigned_technician_id

    with transaction.atomic():
        with scheduling.booking_lock(scheduling.business_date(scheduled_start)):
            violations = scheduling.validate_schedule(
                scheduled_start=scheduled_start,
                duration_minutes=duration_minutes,
                technician=technician,
                service_module=job.service_module,
                catalog_item=job.catalog_item,
                job=job,
                is_owner=is_owner(actor),
                backdate_reason=backdate_reason,
            )
            if violations:
                can_override = (
                    allow_override
                    and is_owner(actor)
                    and override_reason.strip()
                    and {v.code for v in violations} <= {"capacity", "hours"}
                )
                if not can_override:
                    raise SchedulingError(violations)
                job.schedule_override = True
                job.schedule_override_reason = override_reason

            job.scheduled_start = scheduled_start
            job.estimated_duration_minutes = duration_minutes
            job.assigned_technician = technician
            job.reschedule_count += 1
            job.last_reschedule_reason = reason.strip()
            job.save(
                update_fields=[
                    "scheduled_start",
                    "estimated_duration_minutes",
                    "assigned_technician",
                    "reschedule_count",
                    "last_reschedule_reason",
                    "schedule_override",
                    "schedule_override_reason",
                    "updated_at",
                ]
            )
            if old_technician_id != job.assigned_technician_id:
                JobHistory.objects.create(
                    job=job,
                    event_type=JobHistory.EventType.ASSIGNMENT_CHANGED,
                    changed_by=actor,
                    reason=reason,
                    details={
                        "from_technician_id": old_technician_id,
                        "to_technician_id": job.assigned_technician_id,
                    },
                )
            JobHistory.objects.create(
                job=job,
                event_type=JobHistory.EventType.RESCHEDULED,
                changed_by=actor,
                reason=reason,
                details={
                    "old_start": old_start.isoformat() if old_start else None,
                    "new_start": scheduled_start.isoformat(),
                    "old_duration_minutes": old_duration,
                    "new_duration_minutes": duration_minutes,
                },
            )
            record_audit(
                action=AuditLog.Action.UPDATE,
                entity_type="jobs.Job",
                entity_id=job.pk,
                actor=actor,
                before={
                    "scheduled_start": old_start.isoformat() if old_start else None,
                    "duration": old_duration,
                },
                after={
                    "scheduled_start": scheduled_start.isoformat(),
                    "duration": duration_minutes,
                    "reason": reason,
                },
                request=request,
            )
            if violations:
                record_audit(
                    action=AuditLog.Action.OVERRIDE,
                    entity_type="jobs.Job",
                    entity_id=job.pk,
                    actor=actor,
                    reason=override_reason,
                    after={"violations": [v.code for v in violations]},
                    request=request,
                )
    return job


def update_job_details(job: Job, *, actor, reason: str = "", request=None, **fields) -> Job:
    """Update non-schedule record fields with an audited before/after."""
    if job.status == Job.Status.COMPLETED and not is_owner(actor):
        raise PermissionDenied
    if job.status in {Job.Status.CANCELLED, Job.Status.NO_SHOW}:
        raise WorkflowError(_("Cancelled or no-show jobs cannot be edited."))

    allowed = {
        "problem_description",
        "diagnosis",
        "work_performed",
        "internal_notes",
        "customer_visible_notes",
        "labor_charge",
        "other_charge",
        "discount_amount",
        "priority",
        "source",
    }
    changed = {key: value for key, value in fields.items() if key in allowed}
    if not changed:
        return job
    before = snapshot(job, list(changed))
    for key, value in changed.items():
        setattr(job, key, value)
    job.save(update_fields=[*changed.keys(), "updated_at"])
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="jobs.Job",
        entity_id=job.pk,
        actor=actor,
        before=before,
        after=snapshot(job, list(changed)),
        reason=reason,
        request=request,
    )
    return job


def add_part(job: Job, *, actor, request=None, **fields) -> JobPart:
    if job.status in {Job.Status.CANCELLED, Job.Status.NO_SHOW}:
        raise WorkflowError(_("Parts cannot be added to a closed job."))
    if job.status == Job.Status.COMPLETED and not is_owner(actor):
        raise PermissionDenied
    part = JobPart(job=job, **fields)
    part.full_clean()
    part.save()
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="jobs.JobPart",
        entity_id=part.pk,
        actor=actor,
        after=snapshot(part, ["part_name", "purchaser", "quantity"]),
        reason="" if job.status != Job.Status.COMPLETED else _("Completed-job correction"),
        request=request,
    )
    return part


def add_task(job: Job, *, actor, label: str, notes: str = "", request=None) -> JobTask:
    if not label.strip():
        raise WorkflowError(_("Enter a checklist item."))
    task = JobTask.objects.create(job=job, label=label.strip(), notes=notes)
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="jobs.JobTask",
        entity_id=task.pk,
        actor=actor,
        after={"label": task.label},
        request=request,
    )
    return task


def toggle_task(task: JobTask, *, actor, request=None) -> JobTask:
    task.is_done = not task.is_done
    task.done_at = timezone.now() if task.is_done else None
    task.save(update_fields=["is_done", "done_at", "updated_at"])
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="jobs.JobTask",
        entity_id=task.pk,
        actor=actor,
        after={"is_done": task.is_done},
        request=request,
    )
    return task


def _add_module_checklist(job: Job, module_code: str) -> None:
    """Seed the module's suggested checklist on a newly created job."""
    from apps.services.registry import get_config

    config = get_config(module_code)
    if config is None or not config.checklist:
        return
    JobTask.objects.bulk_create(
        [
            JobTask(job=job, label=str(label), sort_order=index)
            for index, label in enumerate(config.checklist)
        ]
    )


class _null_context:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False
