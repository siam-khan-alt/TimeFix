"""Quotation rules (FINANCE.md §6, DATABASE.md §8.1-8.2)."""

from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import AuditLog
from apps.core.services.audit import record_audit, snapshot
from apps.finance.models import Quotation, QuotationLine
from apps.finance.money import money
from apps.finance.services.exceptions import FinanceError

EDITABLE_STATUSES = {Quotation.Status.DRAFT, Quotation.Status.SENT}
TERMINAL_STATUSES = {
    Quotation.Status.ACCEPTED,
    Quotation.Status.REJECTED,
    Quotation.Status.EXPIRED,
}

# Allowed status moves. Quotations are non-binding, so draft → sent is the
# normal path; skipping `sent` is allowed for walk-in deals.
ALLOWED_TRANSITIONS = {
    Quotation.Status.DRAFT: {
        Quotation.Status.SENT,
        Quotation.Status.ACCEPTED,
        Quotation.Status.REJECTED,
        Quotation.Status.EXPIRED,
    },
    Quotation.Status.SENT: {
        Quotation.Status.ACCEPTED,
        Quotation.Status.REJECTED,
        Quotation.Status.EXPIRED,
    },
    Quotation.Status.ACCEPTED: set(),
    Quotation.Status.REJECTED: set(),
    Quotation.Status.EXPIRED: set(),
}


def recalculate(quotation: Quotation, *, save: bool = True) -> Quotation:
    """Recompute cached subtotal/discount/total from the stored lines."""
    subtotal = quotation.lines.aggregate(total=Sum("line_total"))["total"] or Decimal("0")
    subtotal = money(subtotal)
    discount = money(quotation.discount_amount)
    if discount < 0:
        raise FinanceError("Discount cannot be negative.")
    if discount > subtotal:
        raise FinanceError("Discount cannot be greater than the subtotal.")
    quotation.subtotal = subtotal
    quotation.discount_amount = discount
    quotation.total_amount = money(subtotal - discount)
    if save:
        quotation.save(update_fields=["subtotal", "discount_amount", "total_amount", "updated_at"])
    return quotation


def can_edit(quotation: Quotation) -> bool:
    return quotation.status in EDITABLE_STATUSES


@transaction.atomic
def _write_lines(quotation: Quotation, lines) -> None:
    quotation.lines.all().delete()
    for index, line in enumerate(lines):
        QuotationLine.objects.create(
            quotation=quotation,
            description=line["description"],
            quantity=line["quantity"],
            unit_price=money(line["unit_price"]),
            sort_order=index,
        )


@transaction.atomic
def create_quotation(
    *,
    customer,
    issue_date=None,
    valid_until=None,
    job=None,
    notes: str = "",
    terms: str = "",
    discount_amount=0,
    lines=(),
    actor=None,
    request=None,
) -> Quotation:
    quotation = Quotation.objects.create(
        customer=customer,
        job=job,
        issue_date=issue_date or timezone.localdate(),
        valid_until=valid_until,
        notes=notes,
        terms=terms,
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    _write_lines(quotation, lines)
    quotation.discount_amount = money(discount_amount)
    recalculate(quotation, save=False)
    quotation.save()
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="finance.Quotation",
        entity_id=quotation.pk,
        actor=actor,
        after=snapshot(quotation, ["number", "customer_id", "status", "total_amount"]),
        request=request,
    )
    return quotation


@transaction.atomic
def update_quotation(
    quotation: Quotation,
    *,
    issue_date,
    valid_until,
    job,
    notes: str,
    terms: str,
    discount_amount,
    lines=None,
    actor=None,
    request=None,
) -> Quotation:
    if not can_edit(quotation):
        raise FinanceError("Only draft or sent quotations can be edited.")
    before = snapshot(quotation, ["issue_date", "valid_until", "job_id", "discount_amount"])
    if lines is not None:
        _write_lines(quotation, lines)
    quotation.issue_date = issue_date
    quotation.valid_until = valid_until
    quotation.job = job
    quotation.notes = notes
    quotation.terms = terms
    quotation.discount_amount = money(discount_amount)
    recalculate(quotation, save=False)
    quotation.save()
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="finance.Quotation",
        entity_id=quotation.pk,
        actor=actor,
        before=before,
        after=snapshot(quotation, ["issue_date", "valid_until", "job_id", "discount_amount"]),
        request=request,
    )
    return quotation


@transaction.atomic
def set_status(
    quotation: Quotation,
    status: str,
    *,
    actor=None,
    request=None,
) -> Quotation:
    if status not in Quotation.Status.values:
        raise FinanceError("Unknown quotation status.")
    if status == quotation.status:
        return quotation
    allowed = ALLOWED_TRANSITIONS.get(quotation.status, set())
    if status not in allowed:
        raise FinanceError(f"Cannot move a quotation from {quotation.status} to {status}.")
    before = {"status": quotation.status}
    quotation.status = status
    quotation.save(update_fields=["status", "updated_at"])
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="finance.Quotation",
        entity_id=quotation.pk,
        actor=actor,
        before=before,
        after={"status": status},
        request=request,
    )
    return quotation


@transaction.atomic
def quotation_prefill(quotation_id: int) -> dict | None:
    """Read-only job-form prefill values derived from a quotation (FINANCE §6)."""
    quotation = (
        Quotation.objects.select_related("customer")
        .prefetch_related("lines")
        .filter(pk=quotation_id)
        .first()
    )
    if quotation is None:
        return None
    line_text = "; ".join(f"{line.description} x {line.quantity}" for line in quotation.lines.all())
    problem = (
        line_text
        or quotation.notes.strip()
        or str(_("Work as quoted in %(number)s") % {"number": quotation.number})
    )
    return {
        "quotation_id": quotation.pk,
        "number": quotation.number,
        "customer_id": quotation.customer_id,
        "problem_description": problem,
        "labor_charge": quotation.subtotal,
        "discount_amount": quotation.discount_amount,
        "customer_visible_notes": quotation.terms,
        "internal_notes": str(
            _("Copied from quotation %(number)s.") % {"number": quotation.number}
        ),
    }


@transaction.atomic
def link_quotation_to_job(quotation_id: int, job, *, actor=None, request=None) -> None:
    """Link a job created from a quotation prefill; copying is a convenience only."""
    quotation = (
        Quotation.objects.select_for_update()
        .filter(pk=quotation_id, customer_id=job.customer_id)
        .first()
    )
    if quotation is None or quotation.job_id == job.pk:
        return
    if quotation.status in {Quotation.Status.REJECTED, Quotation.Status.EXPIRED}:
        return
    before = {"job_id": quotation.job_id}
    quotation.job = job
    quotation.save(update_fields=["job", "updated_at"])
    record_audit(
        action=AuditLog.Action.UPDATE,
        entity_type="finance.Quotation",
        entity_id=quotation.pk,
        actor=actor,
        before=before,
        after={"job_id": job.pk},
        request=request,
    )


def replace_lines(quotation: Quotation, lines) -> Quotation:
    """Replace all lines of an editable quotation and recalculate totals.

    ``lines`` is an iterable of dicts with description/quantity/unit_price.
    Callers (formsets) must validate first; this service enforces the money
    rules again so scripts cannot bypass them.
    """
    if not can_edit(quotation):
        raise FinanceError("Only draft or sent quotations can be edited.")
    quotation.lines.all().delete()
    for index, line in enumerate(lines):
        QuotationLine.objects.create(
            quotation=quotation,
            description=line["description"],
            quantity=line["quantity"],
            unit_price=money(line["unit_price"]),
            sort_order=index,
        )
    recalculate(quotation)
    return quotation
