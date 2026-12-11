"""Expense rules (FINANCE.md §8, DATABASE.md §8.6-8.7).

Expenses are never hard-deleted: corrections are audited Owner edits.
An expense linked to a job is a direct job cost; otherwise it is an operating
expense. Reports must never count the same row twice.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.core.models import AuditLog
from apps.core.services.audit import record_audit, snapshot
from apps.finance.models import Expense, ExpenseCategory, Payment
from apps.finance.money import money
from apps.finance.services.exceptions import FinanceError

_AUDIT_FIELDS = [
    "expense_date",
    "category_id",
    "amount",
    "paid_to",
    "method",
    "description",
    "job_id",
    "employee_id",
    "equipment_id",
]

_PARTS_WORDS = ("part", "material", "যন্ত্রাংশ", "ম্যাটেরিয়াল")


def create_expense(
    *,
    expense_date,
    category: ExpenseCategory,
    amount,
    paid_to: str = "",
    method: str = Payment.Method.CASH,
    description: str = "",
    job=None,
    employee=None,
    equipment=None,
    actor=None,
    request=None,
) -> Expense:
    amount = money(amount)
    _validate(category=category, amount=amount, method=method)
    if not category.is_active:
        raise FinanceError(_("This expense category is disabled."))
    with transaction.atomic():
        expense = Expense.objects.create(
            expense_date=expense_date,
            category=category,
            amount=amount,
            paid_to=(paid_to or "").strip(),
            method=method,
            description=(description or "").strip(),
            job=job,
            employee=employee,
            equipment=equipment,
            recorded_by=actor if getattr(actor, "is_authenticated", False) else None,
        )
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="finance.Expense",
            entity_id=expense.pk,
            actor=actor,
            after=snapshot(expense, _AUDIT_FIELDS),
            request=request,
        )
    return expense


def update_expense(
    expense: Expense,
    *,
    expense_date,
    category: ExpenseCategory,
    amount,
    paid_to: str = "",
    method: str = Payment.Method.CASH,
    description: str = "",
    job=None,
    employee=None,
    equipment=None,
    actor=None,
    request=None,
) -> Expense:
    amount = money(amount)
    _validate(category=category, amount=amount, method=method)
    with transaction.atomic():
        expense = Expense.objects.select_for_update().get(pk=expense.pk)
        before = snapshot(expense, _AUDIT_FIELDS)
        expense.expense_date = expense_date
        expense.category = category
        expense.amount = amount
        expense.paid_to = (paid_to or "").strip()
        expense.method = method
        expense.description = (description or "").strip()
        expense.job = job
        expense.employee = employee
        expense.equipment = equipment
        expense.save()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="finance.Expense",
            entity_id=expense.pk,
            actor=actor,
            before=before,
            after=snapshot(expense, _AUDIT_FIELDS),
            request=request,
        )
    return expense


def _validate(*, category: ExpenseCategory, amount, method: str) -> None:
    if amount <= 0:
        raise FinanceError(_("Expense amount must be greater than zero."))
    if method not in Payment.Method.values:
        raise FinanceError(_("Unknown payment method."))
    if category is None:
        raise FinanceError(_("Choose an expense category."))


def parts_expense_conflict(job, category: ExpenseCategory) -> bool:
    """Warn when a job-linked parts expense may double count JobPart costs.

    Parts already recorded as business-purchased ``JobPart`` rows are the
    canonical direct cost (FINANCE.md §2.2); a job-linked "parts" expense for
    the same purchase would be counted twice.
    """
    if job is None or category is None:
        return False
    if not any(word in category.name.lower() for word in _PARTS_WORDS):
        return False
    return (
        job.parts.filter(purchaser="business")
        .filter(Q(actual_unit_price__gt=0) | Q(estimated_unit_price__gt=0))
        .exists()
    )
