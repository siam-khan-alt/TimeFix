from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.finance.models import Invoice, InvoiceLine, Payment
from apps.finance.services.exceptions import FinanceError
from apps.finance.services.invoices import (
    customer_outstanding,
    generate_draft_invoice,
    issue_invoice,
    job_payment_status,
    record_payment,
    record_refund,
    update_draft_invoice,
    void_invoice,
)
from apps.jobs.models import Job, JobPart
from apps.jobs.services.lifecycle import transition_job

LIST_URL = reverse("finance:invoice_list")


def _completed_job(job_creator, owner, **overrides):
    job = job_creator(scheduled_start=None, **overrides)
    job.status = Job.Status.IN_PROGRESS
    job.started_at = timezone.now() - timedelta(hours=1)
    job.arrival_at = job.started_at
    job.save(update_fields=["status", "started_at", "arrival_at"])
    transition_job(job, "complete", actor=owner, work_performed="Fixed the fault.")
    job.refresh_from_db()
    return job


@pytest.mark.django_db
def test_completion_creates_one_draft_with_job_charges(job_creator, owner):
    job = job_creator(
        scheduled_start=None,
        labor_charge=Decimal("1200.00"),
        other_charge=Decimal("150.00"),
        discount_amount=Decimal("50.00"),
    )
    JobPart.objects.create(
        job=job,
        part_name="Compressor",
        quantity=Decimal("1"),
        purchaser=JobPart.Purchaser.BUSINESS,
        customer_unit_price=Decimal("4500.00"),
    )
    JobPart.objects.create(
        job=job,
        part_name="Customer gas",
        quantity=Decimal("1"),
        purchaser=JobPart.Purchaser.CUSTOMER,
        estimated_unit_price=Decimal("900.00"),
    )
    job.status = Job.Status.IN_PROGRESS
    job.started_at = timezone.now() - timedelta(hours=1)
    job.save(update_fields=["status", "started_at"])

    transition_job(job, "complete", actor=owner, work_performed="Replaced compressor.")
    invoice = Invoice.objects.get(job=job)

    assert invoice.status == Invoice.Status.DRAFT
    assert invoice.number is None
    assert invoice.lines.count() == 3
    assert invoice.subtotal == Decimal("5850.00")
    assert invoice.discount_amount == Decimal("50.00")
    assert invoice.total_amount == Decimal("5800.00")
    assert invoice.balance == Decimal("5800.00")
    descriptions = list(invoice.lines.values_list("description", flat=True))
    assert "Customer gas" not in descriptions
    assert "Compressor" in descriptions


@pytest.mark.django_db
def test_generate_draft_is_idempotent(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    again = generate_draft_invoice(job, actor=owner)
    assert invoice.pk == again.pk
    assert Invoice.objects.filter(job=job).count() == 1


@pytest.mark.django_db
def test_issue_assigns_number_and_due_date(job_creator, owner, settings_obj):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    invoice = issue_invoice(invoice, actor=owner)
    assert invoice.number.startswith("INV-")
    assert invoice.status == Invoice.Status.ISSUED
    assert invoice.issue_date == timezone.localdate()
    assert invoice.due_date == timezone.localdate() + timedelta(days=settings_obj.invoice_due_days)
    assert AuditLog.objects.filter(action="issue", entity_id=str(invoice.pk)).exists()


@pytest.mark.django_db
def test_zero_total_invoice_is_settled_on_issue(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("0"))
    invoice = generate_draft_invoice(job, actor=owner)
    invoice = issue_invoice(invoice, actor=owner)
    assert invoice.status == Invoice.Status.PAID
    assert invoice.balance == Decimal("0.00")


@pytest.mark.django_db
def test_partial_and_full_payments(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("1850.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    invoice = issue_invoice(invoice, actor=owner)

    payment = record_payment(invoice, amount=Decimal("1000.00"), actor=owner)
    assert payment.number.startswith("RCPT-")
    invoice.refresh_from_db()
    assert invoice.amount_paid == Decimal("1000.00")
    assert invoice.balance == Decimal("850.00")
    assert invoice.status == Invoice.Status.PARTIALLY_PAID

    record_payment(invoice, amount=Decimal("850.00"), actor=owner)
    invoice.refresh_from_db()
    assert invoice.balance == Decimal("0.00")
    assert invoice.status == Invoice.Status.PAID


@pytest.mark.django_db
def test_overpayment_is_rejected(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    invoice = issue_invoice(invoice, actor=owner)
    with pytest.raises(FinanceError):
        record_payment(invoice, amount=Decimal("500.01"), actor=owner)
    assert Payment.objects.count() == 0


@pytest.mark.django_db
def test_payment_rejected_on_draft(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    with pytest.raises(FinanceError):
        record_payment(invoice, amount=Decimal("100.00"), actor=owner)


@pytest.mark.django_db
def test_refund_reverses_payment(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("1850.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    invoice = issue_invoice(invoice, actor=owner)
    record_payment(invoice, amount=Decimal("1850.00"), actor=owner)

    refund = record_refund(invoice, amount=Decimal("200.00"), actor=owner)
    assert refund.number.startswith("RFND-")
    invoice.refresh_from_db()
    assert invoice.amount_paid == Decimal("1650.00")
    assert invoice.balance == Decimal("200.00")
    assert invoice.status == Invoice.Status.PARTIALLY_PAID


@pytest.mark.django_db
def test_refund_cannot_exceed_net_paid(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    invoice = issue_invoice(invoice, actor=owner)
    record_payment(invoice, amount=Decimal("200.00"), actor=owner)
    with pytest.raises(FinanceError):
        record_refund(invoice, amount=Decimal("200.01"), actor=owner)


@pytest.mark.django_db
def test_void_requires_no_net_paid(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    invoice = issue_invoice(invoice, actor=owner)
    record_payment(invoice, amount=Decimal("100.00"), actor=owner)
    with pytest.raises(FinanceError):
        void_invoice(invoice, reason="Wrong customer", actor=owner)

    record_refund(invoice, amount=Decimal("100.00"), actor=owner)
    void_invoice(invoice, reason="Wrong customer", actor=owner)
    invoice.refresh_from_db()
    assert invoice.status == Invoice.Status.VOID
    assert invoice.number  # numbers are never reused
    assert invoice.void_reason == "Wrong customer"

    with pytest.raises(FinanceError):
        void_invoice(invoice, reason="Again", actor=owner)


@pytest.mark.django_db
def test_one_active_invoice_per_job_at_database_level(job_creator, owner):
    job = job_creator(scheduled_start=None)
    generate_draft_invoice(job, actor=owner)
    with pytest.raises(IntegrityError):
        Invoice.objects.create(customer=job.customer, job=job)


@pytest.mark.django_db
def test_draft_can_be_edited_before_issue(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    update_draft_invoice(
        invoice,
        lines=[
            {
                "kind": InvoiceLine.Kind.LABOR,
                "description": "Repair",
                "quantity": Decimal("1"),
                "unit_price": Decimal("750.00"),
            }
        ],
        discount_amount=Decimal("50.00"),
        actor=owner,
    )
    invoice.refresh_from_db()
    assert invoice.total_amount == Decimal("700.00")


@pytest.mark.django_db
def test_issued_invoice_cannot_be_edited(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    invoice = issue_invoice(invoice, actor=owner)
    with pytest.raises(FinanceError):
        update_draft_invoice(invoice, lines=[], discount_amount=0, actor=owner)


@pytest.mark.django_db
def test_technician_cannot_access_invoices(tech_client):
    assert tech_client.get(LIST_URL).status_code == 403


@pytest.mark.django_db
def test_invoice_pages_render(owner_client, job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    assert owner_client.get(LIST_URL).status_code == 200
    response = owner_client.get(reverse("finance:invoice_detail", args=[invoice.pk]))
    assert response.status_code == 200
    assert b"Lines" in response.content

    invoice = issue_invoice(invoice, actor=owner)
    response = owner_client.get(reverse("finance:invoice_detail", args=[invoice.pk]))
    assert invoice.number.encode() in response.content
    assert b"Record payment" in response.content


@pytest.mark.django_db
def test_job_payment_status_follows_invoice(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("1000.00"))
    assert job_payment_status(job) == "not_invoiced"

    invoice = generate_draft_invoice(job, actor=owner)
    assert job_payment_status(job) == "not_invoiced"

    invoice = issue_invoice(invoice, actor=owner)
    assert job_payment_status(job) == "unpaid"

    record_payment(invoice, amount=Decimal("400.00"), actor=owner)
    assert job_payment_status(job) == "partial"

    record_payment(invoice, amount=Decimal("600.00"), actor=owner)
    assert job_payment_status(job) == "paid"

    record_refund(invoice, amount=Decimal("1000.00"), actor=owner)
    assert job_payment_status(job) == "refunded"


@pytest.mark.django_db
def test_customer_outstanding_sums_issued_balances_only(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("1000.00"))
    other = job_creator(scheduled_start=None, labor_charge=Decimal("300.00"))
    first = issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)
    second = issue_invoice(generate_draft_invoice(other, actor=owner), actor=owner)
    draft = generate_draft_invoice(
        job_creator(scheduled_start=None, labor_charge=Decimal("999.00")), actor=owner
    )

    assert customer_outstanding(job.customer) == Decimal("1300.00")
    record_payment(first, amount=Decimal("250.00"), actor=owner)
    assert customer_outstanding(job.customer) == Decimal("1050.00")

    void_invoice(second, reason="Duplicate", actor=owner)
    assert customer_outstanding(job.customer) == Decimal("750.00")
    assert draft.total_amount == Decimal("999.00")


@pytest.mark.django_db
def test_job_and_customer_pages_show_payment_state(owner_client, job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("800.00"))
    invoice = issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)

    response = owner_client.get(reverse("jobs:detail", args=[job.pk]))
    assert response.status_code == 200
    assert b"Payment status" in response.content
    assert b"Unpaid" in response.content

    response = owner_client.get(reverse("customers:detail", args=[job.customer.pk]))
    assert response.status_code == 200
    assert b"Outstanding" in response.content
    assert b"800.00" in response.content

    record_payment(invoice, amount=Decimal("800.00"), actor=owner)
    response = owner_client.get(reverse("jobs:detail", args=[job.pk]))
    assert b"Paid" in response.content
