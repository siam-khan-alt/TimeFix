"""Maintenance-plan register rules.

Plans are operational reminders only: completing a plan visit still creates a
normal Job through the existing scheduling flow, and any invoice/payment
follows the normal finance rules. No automatic job or billing is created here.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import AuditLog
from apps.core.services.audit import record_audit, snapshot
from apps.maintenance.models import MaintenancePlan

_AUDIT_FIELDS = [
    "customer_id",
    "title",
    "start_date",
    "end_date",
    "visit_interval_days",
    "next_visit_date",
    "is_active",
]


class MaintenanceError(Exception):
    """A maintenance-plan rule was violated."""


def _validate(
    *,
    title: str,
    start_date,
    end_date,
    visit_interval_days: int,
    next_visit_date,
) -> None:
    if not (title or "").strip():
        raise MaintenanceError(_("A plan name is required."))
    if not start_date or not end_date:
        raise MaintenanceError(_("Start and end dates are required."))
    if end_date < start_date:
        raise MaintenanceError(_("The end date cannot be before the start date."))
    if visit_interval_days is None or visit_interval_days < 1 or visit_interval_days > 365:
        raise MaintenanceError(_("The visit interval must be between 1 and 365 days."))
    if next_visit_date is not None and next_visit_date < start_date:
        raise MaintenanceError(_("The next visit date cannot be before the plan start."))
    if next_visit_date is not None and next_visit_date > end_date:
        raise MaintenanceError(_("The next visit date must be within the plan period."))


@transaction.atomic
def create_plan(
    *,
    customer,
    title: str,
    start_date,
    end_date,
    visit_interval_days: int = 90,
    next_visit_date=None,
    notes: str = "",
    is_active: bool = True,
    actor=None,
    request=None,
) -> MaintenancePlan:
    if not customer.is_active:
        raise MaintenanceError(_("Archived customers cannot receive new maintenance plans."))
    _validate(
        title=title,
        start_date=start_date,
        end_date=end_date,
        visit_interval_days=visit_interval_days,
        next_visit_date=next_visit_date,
    )
    plan = MaintenancePlan.objects.create(
        customer=customer,
        title=title.strip(),
        start_date=start_date,
        end_date=end_date,
        visit_interval_days=visit_interval_days,
        next_visit_date=next_visit_date,
        notes=(notes or "").strip(),
        is_active=is_active,
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="maintenance.MaintenancePlan",
        entity_id=plan.pk,
        actor=actor,
        after=snapshot(plan, _AUDIT_FIELDS),
        request=request,
    )
    return plan


@transaction.atomic
def update_plan(
    plan: MaintenancePlan,
    *,
    title: str,
    start_date,
    end_date,
    visit_interval_days: int,
    next_visit_date=None,
    notes: str = "",
    is_active: bool = True,
    actor=None,
    request=None,
) -> MaintenancePlan:
    _validate(
        title=title,
        start_date=start_date,
        end_date=end_date,
        visit_interval_days=visit_interval_days,
        next_visit_date=next_visit_date,
    )
    plan = MaintenancePlan.objects.select_for_update().get(pk=plan.pk)
    before = snapshot(plan, _AUDIT_FIELDS)
    plan.title = title.strip()
    plan.start_date = start_date
    plan.end_date = end_date
    plan.visit_interval_days = visit_interval_days
    plan.next_visit_date = next_visit_date
    plan.notes = (notes or "").strip()
    plan.is_active = is_active
    plan.save()
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="maintenance.MaintenancePlan",
        entity_id=plan.pk,
        actor=actor,
        before=before,
        after=snapshot(plan, _AUDIT_FIELDS),
        request=request,
    )
    return plan


def _upcoming_queryset(*, days: int = 30):
    today = timezone.localdate()
    cutoff = today + timedelta(days=days)
    return (
        MaintenancePlan.objects.filter(is_active=True, end_date__gte=today)
        .filter(Q(next_visit_date__lte=cutoff) | Q(end_date__lte=cutoff))
        .select_related("customer")
        .order_by(F("next_visit_date").asc(nulls_last=True), "end_date", "id")
    )


def upcoming_plans(*, days: int = 30, limit: int = 10) -> list[MaintenancePlan]:
    """Active, unexpired plans with a visit or renewal due within ``days``."""
    return list(_upcoming_queryset(days=days)[:limit])


def dashboard_maintenance_attention(*, limit: int = 5) -> dict:
    """Owner dashboard attention items for due or overdue plan visits/renewals."""
    queryset = _upcoming_queryset(days=30)
    return {
        "plans": list(queryset[:limit]),
        "plan_count": queryset.count(),
    }


def customer_maintenance_plans(customer, *, limit: int = 5) -> list[MaintenancePlan]:
    """Recent plans for the owner's customer detail page."""
    return list(
        MaintenancePlan.objects.filter(customer=customer).order_by("-is_active", "end_date", "id")[
            :limit
        ]
    )


@transaction.atomic
def maintenance_plan_prefill(plan_id: int) -> dict | None:
    """Read-only job-form prefill values derived from an active plan."""
    plan = MaintenancePlan.objects.select_related("customer").filter(pk=plan_id).first()
    if plan is None or not plan.is_active or plan.is_expired or not plan.customer.is_active:
        return None
    internal_note = str(_("Copied from maintenance plan %(title)s.") % {"title": plan.title})
    if plan.notes.strip():
        internal_note = f"{internal_note}\n\n{plan.notes.strip()}"
    return {
        "plan_id": plan.pk,
        "title": plan.title,
        "customer_id": plan.customer_id,
        "problem_description": str(
            _("Preventive maintenance visit: %(plan)s") % {"plan": plan.title}
        ),
        "internal_notes": internal_note,
    }


@transaction.atomic
def link_maintenance_plan_to_job(plan_id: int, job, *, actor=None, request=None) -> None:
    """Link a job created from a plan prefill; no plan dates change automatically."""
    plan = MaintenancePlan.objects.select_for_update().filter(pk=plan_id).first()
    if plan is None or plan.customer_id != job.customer_id or not plan.is_active or plan.is_expired:
        return
    if job.maintenance_plan_id == plan.pk:
        return
    before = {"maintenance_plan_id": job.maintenance_plan_id}
    job.maintenance_plan = plan
    job.save(update_fields=["maintenance_plan", "updated_at"])
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="jobs.Job",
        entity_id=job.pk,
        actor=actor,
        before=before,
        after={"maintenance_plan_id": plan.pk},
        request=request,
    )
