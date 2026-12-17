"""Invoice, payment and refund rules (FINANCE.md §3–5, DATABASE.md §8.3-8.5)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import AuditLog, BusinessSettings
from apps.core.services.audit import record_audit, snapshot
from apps.finance.models import Invoice, InvoiceLine, Payment
from apps.finance.money import money
from apps.finance.services.exceptions import FinanceError

LOCKED_STATUSES = {
    Invoice.Status.ISSUED,
    Invoice.Status.PARTIALLY_PAID,
    Invoice.Status.PAID,
}
PAYABLE_STATUSES = LOCKED_STATUSES

BILLED_STATUSES = LOCKED_STATUSES


def job_payment_status(job) -> str:
    """Derive the job payment status (FINANCE.md §5.1). Never stored on Job."""
    invoice = (
        Invoice.objects.filter(job=job)
        .exclude(status__in=[Invoice.Status.DRAFT, Invoice.Status.VOID])
        .first()
    )
    if invoice is None:
        return "not_invoiced"
    if invoice.total_amount == 0 or invoice.balance == 0:
        return "paid"
    if invoice.amount_paid == 0:
        refunded = invoice.payments.filter(payment_type=Payment.Type.REFUND).exists()
        return "refunded" if refunded else "unpaid"
    return "partial"


def customer_outstanding(customer) -> Decimal:
    """Unpaid balance of issued, non-void invoices (FINANCE.md §1)."""
    total = customer.invoices.filter(status__in=BILLED_STATUSES).aggregate(
        balance=Coalesce(Sum("balance"), Decimal("0"))
    )["balance"]
    return money(total)


def dashboard_finance_attention(*, limit: int = 5) -> dict:
    """Overdue open invoices for the owner dashboard's attention list."""
    today = timezone.localdate()
    open_overdue = Invoice.objects.filter(
        status__in=BILLED_STATUSES,
        balance__gt=0,
        due_date__lt=today,
    )
    return {
        "overdue_invoices": list(
            open_overdue.select_related("customer").order_by("due_date", "id")[:limit]
        ),
        "overdue_invoice_count": open_overdue.count(),
    }


def _net_paid(invoice: Invoice) -> Decimal:
    totals = invoice.payments.aggregate(
        payments=Coalesce(
            Sum("amount", filter=Q(payment_type=Payment.Type.PAYMENT)),
            Decimal("0"),
        ),
        refunds=Coalesce(
            Sum("amount", filter=Q(payment_type=Payment.Type.REFUND)),
            Decimal("0"),
        ),
    )
    return money(totals["payments"] - totals["refunds"])


def recalculate(invoice: Invoice, *, save: bool = True) -> Invoice:
    """Recompute cached subtotal/discount/total/paid/balance and status."""
    subtotal = invoice.lines.aggregate(total=Sum("line_total"))["total"] or Decimal("0")
    subtotal = money(subtotal)
    discount = money(invoice.discount_amount)
    if discount < 0:
        raise FinanceError("Discount cannot be negative.")
    if discount > subtotal:
        raise FinanceError("Discount cannot be greater than the subtotal.")
    total = money(subtotal - discount)

    net_paid = _net_paid(invoice)
    if net_paid < 0:
        raise FinanceError("Refunds cannot exceed the amount paid.")
    if net_paid > total:
        raise FinanceError("Payments cannot exceed the invoice total.")

    invoice.subtotal = subtotal
    invoice.discount_amount = discount
    invoice.total_amount = total
    invoice.amount_paid = net_paid
    invoice.balance = money(total - net_paid)
    invoice.status = _derive_status(invoice, net_paid)
    if save:
        invoice.save(
            update_fields=[
                "subtotal",
                "discount_amount",
                "total_amount",
                "amount_paid",
                "balance",
                "status",
                "updated_at",
            ]
        )
    return invoice


def _derive_status(invoice: Invoice, net_paid: Decimal) -> str:
    if invoice.status in {Invoice.Status.DRAFT, Invoice.Status.VOID}:
        return invoice.status
    if invoice.total_amount == 0:
        return Invoice.Status.PAID
    if net_paid <= 0:
        return Invoice.Status.ISSUED
    if net_paid < invoice.total_amount:
        return Invoice.Status.PARTIALLY_PAID
    return Invoice.Status.PAID


@transaction.atomic
def generate_draft_invoice(job, *, actor=None, request=None) -> Invoice:
    """Idempotently create one draft invoice for a completed job."""
    from apps.jobs.models import Job, JobPart

    Job.objects.select_for_update().get(pk=job.pk)
    existing = (
        Invoice.objects.select_for_update()
        .filter(job=job)
        .exclude(status=Invoice.Status.VOID)
        .first()
    )
    if existing is not None:
        return existing

    invoice = Invoice.objects.create(
        customer=job.customer,
        job=job,
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
        terms=BusinessSettings.get_solo().invoice_footer,
    )
    lines: list[InvoiceLine] = []
    order = 0
    if job.labor_charge and job.labor_charge > 0:
        lines.append(
            InvoiceLine(
                invoice=invoice,
                kind=InvoiceLine.Kind.LABOR,
                description=str(_("Labor charge")),
                quantity=Decimal("1"),
                unit_price=money(job.labor_charge),
                sort_order=order,
            )
        )
        order += 1
    for part in job.parts.filter(
        purchaser=JobPart.Purchaser.BUSINESS,
        customer_unit_price__gt=0,
    ).order_by("id"):
        lines.append(
            InvoiceLine(
                invoice=invoice,
                kind=InvoiceLine.Kind.PART,
                description=part.part_name,
                quantity=part.quantity,
                unit_price=money(part.customer_unit_price),
                job_part=part,
                sort_order=order,
            )
        )
        order += 1
    if job.other_charge and job.other_charge > 0:
        lines.append(
            InvoiceLine(
                invoice=invoice,
                kind=InvoiceLine.Kind.OTHER,
                description=str(_("Other charge")),
                quantity=Decimal("1"),
                unit_price=money(job.other_charge),
                sort_order=order,
            )
        )
    for line in lines:
        line.save()

    subtotal = money(sum((line.line_total for line in lines), Decimal("0")))
    invoice.discount_amount = money(min(job.discount_amount or 0, subtotal))
    recalculate(invoice, save=False)
    invoice.save()
    for line in lines:
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="finance.InvoiceLine",
            entity_id=line.pk,
            actor=actor,
            after=snapshot(line, ["kind", "description", "line_total"]),
            request=request,
        )
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="finance.Invoice",
        entity_id=invoice.pk,
        actor=actor,
        after=snapshot(invoice, ["customer_id", "job_id", "status", "total_amount"]),
        request=request,
    )
    return invoice


@transaction.atomic
def update_draft_invoice(
    invoice: Invoice,
    *,
    lines,
    discount_amount,
    notes: str = "",
    terms: str = "",
    actor=None,
    request=None,
) -> Invoice:
    if invoice.status != Invoice.Status.DRAFT:
        raise FinanceError("Only draft invoices can be edited.")
    Invoice.objects.select_for_update().get(pk=invoice.pk)
    before = snapshot(invoice, ["discount_amount", "total_amount"])
    invoice.lines.all().delete()
    for index, line in enumerate(lines):
        invoice.lines.create(
            kind=line.get("kind", InvoiceLine.Kind.OTHER),
            description=line["description"],
            quantity=line["quantity"],
            unit_price=money(line["unit_price"]),
            sort_order=index,
        )
    invoice.discount_amount = money(discount_amount)
    invoice.notes = notes
    invoice.terms = terms
    recalculate(invoice, save=False)
    invoice.save()
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="finance.Invoice",
        entity_id=invoice.pk,
        actor=actor,
        before=before,
        after=snapshot(invoice, ["discount_amount", "total_amount"]),
        request=request,
    )
    return invoice


@transaction.atomic
def issue_invoice(invoice: Invoice, *, actor=None, request=None) -> Invoice:
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status != Invoice.Status.DRAFT:
        raise FinanceError("Only a draft invoice can be issued.")
    recalculate(invoice, save=False)
    settings_obj = BusinessSettings.get_solo()
    invoice.issue_date = timezone.localdate()
    invoice.due_date = invoice.issue_date + timedelta(days=settings_obj.invoice_due_days)
    if invoice.total_amount == 0:
        invoice.status = Invoice.Status.PAID
    else:
        invoice.status = Invoice.Status.ISSUED
    invoice.save()
    record_audit(
        action=AuditLog.Action.ISSUE,
        entity_type="finance.Invoice",
        entity_id=invoice.pk,
        actor=actor,
        after=snapshot(invoice, ["number", "status", "issue_date", "total_amount"]),
        request=request,
    )
    return invoice


@transaction.atomic
def void_invoice(invoice: Invoice, *, reason: str, actor=None, request=None) -> Invoice:
    if not reason.strip():
        raise FinanceError("A void reason is required.")
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status == Invoice.Status.VOID:
        raise FinanceError("This invoice is already void.")
    if invoice.status == Invoice.Status.DRAFT:
        raise FinanceError("Draft invoices are deleted by discarding, not voided.")
    recalculate(invoice, save=False)
    if invoice.amount_paid != 0:
        raise FinanceError("Refund all payments before voiding this invoice.")
    previous_status = invoice.status
    invoice.status = Invoice.Status.VOID
    invoice.voided_at = timezone.now()
    invoice.void_reason = reason.strip()
    invoice.save()
    record_audit(
        action=AuditLog.Action.VOID,
        entity_type="finance.Invoice",
        entity_id=invoice.pk,
        actor=actor,
        before={"status": previous_status},
        after={"status": Invoice.Status.VOID, "reason": invoice.void_reason},
        reason=invoice.void_reason,
        request=request,
    )
    return invoice


@transaction.atomic
def record_payment(
    invoice: Invoice,
    *,
    amount,
    method: str = Payment.Method.CASH,
    reference: str = "",
    paid_at=None,
    received_by=None,
    notes: str = "",
    actor=None,
    request=None,
) -> Payment:
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    recalculate(invoice)
    if invoice.status not in PAYABLE_STATUSES:
        raise FinanceError("Payments are only allowed against an issued invoice.")
    amount = money(amount)
    if amount <= 0:
        raise FinanceError("Payment amount must be greater than zero.")
    if amount > invoice.balance:
        raise FinanceError("Payment cannot exceed the invoice balance.")
    if method not in Payment.Method.values:
        raise FinanceError("Unknown payment method.")
    payment = Payment.objects.create(
        invoice=invoice,
        payment_type=Payment.Type.PAYMENT,
        amount=amount,
        method=method,
        reference=reference.strip(),
        paid_at=paid_at or timezone.now(),
        received_by=received_by,
        recorded_by=actor if getattr(actor, "is_authenticated", False) else None,
        notes=notes,
    )
    recalculate(invoice)
    record_audit(
        action=AuditLog.Action.PAYMENT,
        entity_type="finance.Payment",
        entity_id=payment.pk,
        actor=actor,
        after=snapshot(payment, ["number", "invoice_id", "payment_type", "amount", "method"]),
        request=request,
    )
    return payment


@transaction.atomic
def record_refund(
    invoice: Invoice,
    *,
    amount,
    method: str = Payment.Method.CASH,
    reference: str = "",
    paid_at=None,
    received_by=None,
    notes: str = "",
    actor=None,
    request=None,
) -> Payment:
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    recalculate(invoice)
    if invoice.status not in PAYABLE_STATUSES:
        raise FinanceError("Refunds are only allowed against an issued invoice.")
    amount = money(amount)
    if amount <= 0:
        raise FinanceError("Refund amount must be greater than zero.")
    if amount > invoice.amount_paid:
        raise FinanceError("Refund cannot exceed the net amount paid.")
    if method not in Payment.Method.values:
        raise FinanceError("Unknown payment method.")
    refund = Payment.objects.create(
        invoice=invoice,
        payment_type=Payment.Type.REFUND,
        amount=amount,
        method=method,
        reference=reference.strip(),
        paid_at=paid_at or timezone.now(),
        received_by=received_by,
        recorded_by=actor if getattr(actor, "is_authenticated", False) else None,
        notes=notes,
    )
    recalculate(invoice)
    record_audit(
        action=AuditLog.Action.REFUND,
        entity_type="finance.Payment",
        entity_id=refund.pk,
        actor=actor,
        after=snapshot(refund, ["number", "invoice_id", "payment_type", "amount", "method"]),
        request=request,
    )
    return refund
