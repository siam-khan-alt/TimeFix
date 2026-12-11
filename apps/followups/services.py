"""Follow-up, contact log, complaint and feedback rules (BUSINESS_RULES.md §9)."""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import AuditLog, BusinessSettings
from apps.core.services.audit import record_audit, snapshot
from apps.followups.models import Complaint, ContactLog, Feedback, FollowUp


class FollowUpError(Exception):
    """A follow-up/complaint/feedback rule was violated."""


@transaction.atomic
def create_follow_up(
    *,
    customer,
    due_date,
    follow_up_type: str = FollowUp.Type.POST_SERVICE,
    job=None,
    contact_method: str = FollowUp.Channel.PHONE,
    assigned_to=None,
    actor=None,
    request=None,
) -> FollowUp:
    if follow_up_type not in FollowUp.Type.values:
        raise FollowUpError(_("Unknown follow-up type."))
    if contact_method not in FollowUp.Channel.values:
        raise FollowUpError(_("Unknown contact method."))
    if job is not None and job.customer_id != customer.pk:
        raise FollowUpError(_("The selected job belongs to another customer."))
    follow_up = FollowUp.objects.create(
        customer=customer,
        job=job,
        follow_up_type=follow_up_type,
        due_date=due_date,
        contact_method=contact_method,
        assigned_to=assigned_to,
    )
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="followups.FollowUp",
        entity_id=follow_up.pk,
        actor=actor,
        after=snapshot(
            follow_up,
            ["customer_id", "job_id", "follow_up_type", "due_date", "status", "contact_method"],
        ),
        request=request,
    )
    return follow_up


@transaction.atomic
def complete_follow_up(
    follow_up: FollowUp,
    *,
    outcome: str,
    contact_method: str | None = None,
    actor=None,
    request=None,
) -> FollowUp:
    if not (outcome or "").strip():
        raise FollowUpError(_("Record the outcome before completing a follow-up."))
    follow_up = FollowUp.objects.select_for_update().get(pk=follow_up.pk)
    if follow_up.status != FollowUp.Status.PENDING:
        raise FollowUpError(_("Only a pending follow-up can be completed."))

    previous_status = follow_up.status
    follow_up.status = FollowUp.Status.COMPLETED
    follow_up.outcome = outcome.strip()
    follow_up.completed_at = timezone.now()
    follow_up.completed_by = actor if getattr(actor, "is_authenticated", False) else None
    if contact_method in FollowUp.Channel.values:
        follow_up.contact_method = contact_method
    follow_up.save()

    ContactLog.objects.create(
        customer=follow_up.customer,
        job=follow_up.job,
        follow_up=follow_up,
        channel=follow_up.contact_method,
        direction=ContactLog.Direction.OUTBOUND,
        summary=follow_up.outcome,
        contacted_by=follow_up.completed_by,
    )
    record_audit(
        action=AuditLog.Action.STATUS_CHANGE,
        entity_type="followups.FollowUp",
        entity_id=follow_up.pk,
        actor=actor,
        before={"status": previous_status},
        after=snapshot(follow_up, ["status", "completed_at", "outcome"]),
        request=request,
    )
    return follow_up


@transaction.atomic
def skip_follow_up(follow_up: FollowUp, *, reason: str, actor=None, request=None) -> FollowUp:
    if not (reason or "").strip():
        raise FollowUpError(_("A reason is required to skip a follow-up."))
    follow_up = FollowUp.objects.select_for_update().get(pk=follow_up.pk)
    if follow_up.status != FollowUp.Status.PENDING:
        raise FollowUpError(_("Only a pending follow-up can be skipped."))
    follow_up.status = FollowUp.Status.SKIPPED
    follow_up.outcome = reason.strip()
    follow_up.save(update_fields=["status", "outcome", "updated_at"])
    record_audit(
        action=AuditLog.Action.STATUS_CHANGE,
        entity_type="followups.FollowUp",
        entity_id=follow_up.pk,
        actor=actor,
        before={"status": FollowUp.Status.PENDING},
        after={"status": FollowUp.Status.SKIPPED, "reason": follow_up.outcome},
        reason=follow_up.outcome,
        request=request,
    )
    return follow_up


def log_contact(
    *,
    customer,
    channel: str,
    direction: str,
    summary: str,
    job=None,
    follow_up=None,
    outcome: str = "",
    contacted_at=None,
    actor=None,
    request=None,
) -> ContactLog:
    if not (summary or "").strip():
        raise FollowUpError(_("A contact summary is required."))
    if channel not in ContactLog.Channel.values:
        raise FollowUpError(_("Unknown contact channel."))
    if direction not in ContactLog.Direction.values:
        raise FollowUpError(_("Unknown contact direction."))
    if job is not None and job.customer_id != customer.pk:
        raise FollowUpError(_("The selected job belongs to another customer."))
    with transaction.atomic():
        record = ContactLog.objects.create(
            customer=customer,
            job=job,
            follow_up=follow_up,
            channel=channel,
            direction=direction,
            summary=summary.strip(),
            outcome=(outcome or "").strip(),
            contacted_at=contacted_at or timezone.now(),
            contacted_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="followups.ContactLog",
            entity_id=record.pk,
            actor=actor,
            after=snapshot(record, ["customer_id", "channel", "direction", "outcome"]),
            request=request,
        )
    return record


@transaction.atomic
def create_complaint(
    *,
    customer,
    description: str,
    severity: str = Complaint.Severity.MEDIUM,
    job=None,
    actor=None,
    request=None,
) -> Complaint:
    if not (description or "").strip():
        raise FollowUpError(_("A complaint description is required."))
    if severity not in Complaint.Severity.values:
        raise FollowUpError(_("Unknown complaint severity."))
    if job is not None and job.customer_id != customer.pk:
        raise FollowUpError(_("The selected job belongs to another customer."))
    complaint = Complaint.objects.create(
        customer=customer,
        job=job,
        description=description.strip(),
        severity=severity,
    )
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="followups.Complaint",
        entity_id=complaint.pk,
        actor=actor,
        after=snapshot(complaint, ["customer_id", "job_id", "severity", "status"]),
        request=request,
    )
    return complaint


@transaction.atomic
def update_complaint_status(
    complaint: Complaint,
    *,
    status: str,
    resolution_notes: str = "",
    actor=None,
    request=None,
) -> Complaint:
    if status not in Complaint.Status.values:
        raise FollowUpError(_("Unknown complaint status."))
    complaint = Complaint.objects.select_for_update().get(pk=complaint.pk)
    if complaint.status == Complaint.Status.CLOSED and status != Complaint.Status.CLOSED:
        raise FollowUpError(_("A closed complaint cannot be reopened."))
    closing = status in {Complaint.Status.RESOLVED, Complaint.Status.CLOSED}
    if closing and not (resolution_notes or complaint.resolution_notes or "").strip():
        raise FollowUpError(_("Resolution notes are required before resolving a complaint."))

    previous_status = complaint.status
    complaint.status = status
    if resolution_notes.strip():
        complaint.resolution_notes = resolution_notes.strip()
    if closing:
        complaint.resolved_at = timezone.now()
        complaint.resolved_by = actor if getattr(actor, "is_authenticated", False) else None
    complaint.save()

    record_audit(
        action=AuditLog.Action.STATUS_CHANGE,
        entity_type="followups.Complaint",
        entity_id=complaint.pk,
        actor=actor,
        before={"status": previous_status},
        after=snapshot(complaint, ["status", "resolved_at", "resolution_notes"]),
        request=request,
    )
    return complaint


@transaction.atomic
def record_feedback(
    job,
    *,
    rating: int,
    comments: str = "",
    source: str = Feedback.Source.PHONE,
    actor=None,
    request=None,
) -> Feedback:
    from apps.jobs.models import Job

    if job.status != Job.Status.COMPLETED:
        raise FollowUpError(_("Feedback can be recorded after the job is completed."))
    try:
        rating = int(rating)
    except (TypeError, ValueError) as error:
        raise FollowUpError(_("Rating must be a number from 1 to 5.")) from error
    if not 1 <= rating <= 5:
        raise FollowUpError(_("Rating must be from 1 to 5."))
    if source not in Feedback.Source.values:
        raise FollowUpError(_("Unknown feedback source."))
    if Feedback.objects.filter(job=job).exists():
        raise FollowUpError(_("Feedback is already recorded for this job."))
    feedback = Feedback.objects.create(
        job=job,
        customer=job.customer,
        rating=rating,
        comments=(comments or "").strip(),
        source=source,
        recorded_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="followups.Feedback",
        entity_id=feedback.pk,
        actor=actor,
        after=snapshot(feedback, ["job_id", "customer_id", "rating", "source"]),
        request=request,
    )
    return feedback


def pending_follow_ups():
    return FollowUp.objects.filter(status=FollowUp.Status.PENDING).select_related(
        "customer", "job", "assigned_to"
    )


def overdue_follow_ups():
    return pending_follow_ups().filter(due_date__lt=timezone.localdate())


def due_today_follow_ups():
    return pending_follow_ups().filter(due_date=timezone.localdate())


def open_complaints():
    return Complaint.objects.exclude(
        status__in=[Complaint.Status.RESOLVED, Complaint.Status.CLOSED]
    ).select_related("customer", "job")


def dashboard_attention() -> dict:
    return {
        "overdue_follow_ups": list(overdue_follow_ups().order_by("due_date")[:5]),
        "overdue_follow_up_count": overdue_follow_ups().count(),
        "due_today_follow_up_count": due_today_follow_ups().count(),
        "open_complaints": list(open_complaints().order_by("-opened_at")[:5]),
        "open_complaint_count": open_complaints().count(),
    }


def job_followup_suggestion(job):
    """BR-606: suggest (never auto-create) a follow-up after completion."""
    from apps.jobs.models import Job

    if job.status != Job.Status.COMPLETED:
        return None
    if FollowUp.objects.filter(job=job).exists():
        return None
    settings_obj = BusinessSettings.get_solo()
    completed_day = (
        timezone.localdate(job.completed_at) if job.completed_at else timezone.localdate()
    )
    return {
        "due_date": completed_day + timedelta(days=settings_obj.follow_up_default_days),
        "follow_up_type": FollowUp.Type.POST_SERVICE,
    }


def job_feedback(job):
    return Feedback.objects.filter(job=job).first()


def customer_contact_log(customer, *, limit: int = 10):
    return customer.contact_logs.select_related("job", "contacted_by")[:limit]


def customer_open_follow_ups(customer, *, limit: int = 5):
    return customer.follow_ups.filter(status=FollowUp.Status.PENDING).order_by("due_date")[:limit]


def customer_open_complaints(customer, *, limit: int = 5):
    return customer.complaints.exclude(
        status__in=[Complaint.Status.RESOLVED, Complaint.Status.CLOSED]
    ).order_by("-opened_at")[:limit]
