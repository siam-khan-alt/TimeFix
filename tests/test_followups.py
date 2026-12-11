from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.customers.models import Customer
from apps.followups.models import Complaint, ContactLog, Feedback, FollowUp
from apps.followups.services import (
    FollowUpError,
    complete_follow_up,
    create_complaint,
    create_follow_up,
    dashboard_attention,
    job_followup_suggestion,
    log_contact,
    record_feedback,
    skip_follow_up,
    update_complaint_status,
)
from apps.jobs.models import Job
from apps.jobs.services.lifecycle import transition_job

LIST_URL = reverse("followups:list")
COMPLAINT_LIST_URL = reverse("followups:complaint_list")


def _completed_job(job_creator, owner, **overrides):
    job = job_creator(scheduled_start=None, **overrides)
    job.status = Job.Status.IN_PROGRESS
    job.started_at = timezone.now() - timedelta(hours=1)
    job.arrival_at = job.started_at
    job.save(update_fields=["status", "started_at", "arrival_at"])
    transition_job(job, "complete", actor=owner, work_performed="Fixed it.")
    job.refresh_from_db()
    return job


def _follow_up(customer, owner, **overrides):
    data = {
        "customer": customer,
        "due_date": timezone.localdate(),
        "actor": owner,
    }
    data.update(overrides)
    return create_follow_up(**data)


@pytest.mark.django_db
def test_create_follow_up_is_pending_and_audited(customer, owner):
    follow_up = _follow_up(customer, owner)

    assert follow_up.status == FollowUp.Status.PENDING
    assert follow_up.is_overdue is False
    audit = AuditLog.objects.get(entity_type="followups.FollowUp", entity_id=str(follow_up.pk))
    assert audit.action == AuditLog.Action.CREATE


@pytest.mark.django_db
def test_follow_up_rejects_unknown_type(customer, owner):
    with pytest.raises(FollowUpError):
        _follow_up(customer, owner, follow_up_type="nonsense")


@pytest.mark.django_db
def test_job_must_belong_to_the_customer(customer, owner, job_creator):
    job = job_creator(scheduled_start=None)
    other = Customer.objects.create(name="Other", phone="01899999999")

    with pytest.raises(FollowUpError):
        _follow_up(other, owner, job=job)


@pytest.mark.django_db
def test_completing_logs_contact_and_audits(customer, owner):
    follow_up = _follow_up(customer, owner)

    complete_follow_up(follow_up, outcome="Customer happy, no issues.", actor=owner)
    follow_up.refresh_from_db()

    assert follow_up.status == FollowUp.Status.COMPLETED
    assert follow_up.completed_at is not None
    assert follow_up.completed_by == owner
    log = ContactLog.objects.get(follow_up=follow_up)
    assert log.summary == "Customer happy, no issues."
    assert log.direction == ContactLog.Direction.OUTBOUND
    assert AuditLog.objects.filter(
        entity_type="followups.FollowUp",
        entity_id=str(follow_up.pk),
        action=AuditLog.Action.STATUS_CHANGE,
    ).exists()


@pytest.mark.django_db
def test_complete_requires_outcome_and_pending_status(customer, owner):
    follow_up = _follow_up(customer, owner)

    with pytest.raises(FollowUpError):
        complete_follow_up(follow_up, outcome="   ", actor=owner)

    complete_follow_up(follow_up, outcome="Done", actor=owner)
    with pytest.raises(FollowUpError):
        complete_follow_up(follow_up, outcome="Again", actor=owner)


@pytest.mark.django_db
def test_skip_requires_reason(customer, owner):
    follow_up = _follow_up(customer, owner)

    with pytest.raises(FollowUpError):
        skip_follow_up(follow_up, reason="", actor=owner)

    skip_follow_up(follow_up, reason="Customer unreachable", actor=owner)
    follow_up.refresh_from_db()
    assert follow_up.status == FollowUp.Status.SKIPPED
    assert follow_up.outcome == "Customer unreachable"


@pytest.mark.django_db
def test_overdue_is_derived(customer, owner):
    yesterday = timezone.localdate() - timedelta(days=1)
    follow_up = _follow_up(customer, owner, due_date=yesterday)

    assert follow_up.is_overdue is True
    assert FollowUp.objects.filter(pk=follow_up.pk, status="pending").exists()
    complete_follow_up(follow_up, outcome="Called", actor=owner)
    follow_up.refresh_from_db()
    assert follow_up.is_overdue is False


@pytest.mark.django_db
def test_log_contact_validates_and_audits(customer, owner):
    with pytest.raises(FollowUpError):
        log_contact(
            customer=customer,
            channel="phone",
            direction="outbound",
            summary="  ",
            actor=owner,
        )

    entry = log_contact(
        customer=customer,
        channel="whatsapp",
        direction="inbound",
        summary="Asked about tomorrow's visit.",
        actor=owner,
    )
    assert entry.contacted_by == owner
    assert AuditLog.objects.filter(
        entity_type="followups.ContactLog", entity_id=str(entry.pk)
    ).exists()


@pytest.mark.django_db
def test_complaint_resolution_requires_notes(customer, owner):
    complaint = create_complaint(
        customer=customer,
        description="Job left dirty.",
        severity=Complaint.Severity.HIGH,
        actor=owner,
    )
    assert complaint.is_open is True

    with pytest.raises(FollowUpError):
        update_complaint_status(complaint, status="resolved", resolution_notes="", actor=owner)

    update_complaint_status(
        complaint,
        status="resolved",
        resolution_notes="Revisited and cleaned.",
        actor=owner,
    )
    complaint.refresh_from_db()
    assert complaint.status == Complaint.Status.RESOLVED
    assert complaint.resolved_at is not None
    assert complaint.resolved_by == owner
    assert complaint.is_open is False


@pytest.mark.django_db
def test_closed_complaint_is_terminal(customer, owner):
    complaint = create_complaint(customer=customer, description="Noisy", actor=owner)
    update_complaint_status(complaint, status="closed", resolution_notes="Handled", actor=owner)
    with pytest.raises(FollowUpError):
        update_complaint_status(complaint, status="open", actor=owner)


@pytest.mark.django_db
def test_feedback_is_one_per_job_and_requires_completion(job_creator, owner):
    job = _completed_job(job_creator, owner)
    feedback = record_feedback(job, rating=5, comments="Great work", actor=owner)

    assert feedback.customer == job.customer
    with pytest.raises(FollowUpError):
        record_feedback(job, rating=4, actor=owner)

    other = job_creator(scheduled_start=None)
    with pytest.raises(FollowUpError):
        record_feedback(other, rating=4, actor=owner)

    with pytest.raises(FollowUpError):
        record_feedback(job, rating=7, actor=owner)


@pytest.mark.django_db
def test_job_followup_suggestion_after_completion(job_creator, owner, settings_obj):
    job = _completed_job(job_creator, owner)

    suggestion = job_followup_suggestion(job)
    assert suggestion is not None
    expected = timezone.localdate(job.completed_at) + timedelta(
        days=settings_obj.follow_up_default_days
    )
    assert suggestion["due_date"] == expected

    _follow_up(job.customer, owner, job=job)
    assert job_followup_suggestion(job) is None

    open_job = job_creator(scheduled_start=None)
    assert job_followup_suggestion(open_job) is None


@pytest.mark.django_db
def test_dashboard_attention_counts(customer, owner):
    _follow_up(customer, owner, due_date=timezone.localdate() - timedelta(days=2))
    create_complaint(customer=customer, description="Issue", actor=owner)

    attention = dashboard_attention()
    assert attention["overdue_follow_up_count"] == 1
    assert attention["open_complaint_count"] == 1
    assert len(attention["overdue_follow_ups"]) == 1
    assert len(attention["open_complaints"]) == 1


@pytest.mark.django_db
def test_owner_can_manage_follow_ups_via_views(owner_client, customer, owner):
    response = owner_client.get(LIST_URL)
    assert response.status_code == 200

    response = owner_client.post(
        reverse("followups:create"),
        {
            "customer": customer.pk,
            "follow_up_type": "post_service",
            "due_date": timezone.localdate().isoformat(),
            "contact_method": "phone",
            "assigned_to": "",
        },
    )
    assert response.status_code == 302
    follow_up = FollowUp.objects.get()
    assert follow_up.status == FollowUp.Status.PENDING

    response = owner_client.post(
        reverse("followups:complete", args=[follow_up.pk]),
        {"outcome": "Called, all good.", "contact_method": "phone"},
    )
    assert response.status_code == 302
    follow_up.refresh_from_db()
    assert follow_up.status == FollowUp.Status.COMPLETED


@pytest.mark.django_db
def test_owner_can_log_contact_and_complaint_via_views(owner_client, customer, owner):
    response = owner_client.post(
        reverse("followups:contact_create"),
        {
            "customer": customer.pk,
            "channel": "phone",
            "direction": "outbound",
            "summary": "Reminder call",
            "outcome": "Confirmed",
            "contacted_at": "",
        },
    )
    assert response.status_code == 302
    assert ContactLog.objects.filter(customer=customer).count() == 1

    response = owner_client.post(
        reverse("followups:complaint_create"),
        {
            "customer": customer.pk,
            "description": "Late arrival",
            "severity": "medium",
        },
    )
    assert response.status_code == 302
    complaint = Complaint.objects.get()
    assert complaint.status == Complaint.Status.OPEN

    response = owner_client.get(reverse("followups:complaint_detail", args=[complaint.pk]))
    assert response.status_code == 200
    assert b"Late arrival" in response.content


@pytest.mark.django_db
def test_feedback_page_records_rating(owner_client, job_creator, owner):
    job = _completed_job(job_creator, owner)
    response = owner_client.get(reverse("followups:feedback_create"), {"job": job.pk})
    assert response.status_code == 200

    response = owner_client.post(
        reverse("followups:feedback_create") + f"?job={job.pk}",
        {"rating": "4", "comments": "Polite and quick", "source": "phone"},
    )
    assert response.status_code == 302
    feedback = Feedback.objects.get(job=job)
    assert feedback.rating == 4


@pytest.mark.django_db
def test_customer_page_shows_contact_log(owner_client, customer, owner):
    log_contact(
        customer=customer,
        channel="phone",
        direction="outbound",
        summary="Explained the warranty terms.",
        actor=owner,
    )
    response = owner_client.get(reverse("customers:detail", args=[customer.pk]))
    assert response.status_code == 200
    assert b"Explained the warranty terms." in response.content


@pytest.mark.django_db
def test_technician_cannot_access_follow_ups(tech_client):
    assert tech_client.get(LIST_URL).status_code == 403
    assert tech_client.get(COMPLAINT_LIST_URL).status_code == 403
