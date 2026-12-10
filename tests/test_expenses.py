from __future__ import annotations

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.finance.models import Expense, ExpenseCategory
from apps.finance.services.exceptions import FinanceError
from apps.finance.services.expenses import (
    create_expense,
    parts_expense_conflict,
    update_expense,
)
from apps.jobs.models import JobPart

LIST_URL = reverse("finance:expense_list")


def _category(name: str = "Transport") -> ExpenseCategory:
    return ExpenseCategory.objects.get(name=name)


@pytest.mark.django_db
def test_create_operating_expense_is_audited(owner):
    expense = create_expense(
        expense_date=timezone.localdate(),
        category=_category(),
        amount=Decimal("250.50"),
        paid_to="Rahim",
        description="CNG fare",
        actor=owner,
    )

    assert expense.is_direct_cost is False
    assert expense.amount == Decimal("250.50")
    assert expense.recorded_by == owner
    audit = AuditLog.objects.get(entity_type="finance.Expense", entity_id=str(expense.pk))
    assert audit.action == AuditLog.Action.CREATE
    assert audit.after["amount"] == "250.50"


@pytest.mark.django_db
def test_job_linked_expense_is_direct_cost(job_creator, owner):
    job = job_creator(scheduled_start=None)
    expense = create_expense(
        expense_date=job.created_at.date(),
        category=_category("Parts & Materials"),
        amount=Decimal("120.00"),
        job=job,
        actor=owner,
    )

    assert expense.is_direct_cost is True
    assert job.expenses.count() == 1


@pytest.mark.django_db
def test_amount_must_be_positive(owner, job_creator):
    with pytest.raises(FinanceError):
        create_expense(
            expense_date=timezone.localdate(),
            category=_category(),
            amount=Decimal("0.00"),
            actor=owner,
        )


@pytest.mark.django_db
def test_inactive_category_blocks_new_expenses(owner):
    category = _category()
    category.is_active = False
    category.save(update_fields=["is_active"])

    with pytest.raises(FinanceError):
        create_expense(
            expense_date=timezone.localdate(),
            category=category,
            amount=Decimal("10.00"),
            actor=owner,
        )


@pytest.mark.django_db
def test_update_expense_is_audited(owner):
    expense = create_expense(
        expense_date=timezone.localdate(),
        category=_category(),
        amount=Decimal("50.00"),
        actor=owner,
    )

    update_expense(
        expense,
        expense_date=expense.expense_date,
        category=_category("Utilities"),
        amount=Decimal("75.00"),
        description="Corrected bill",
        actor=owner,
    )

    expense.refresh_from_db()
    assert expense.amount == Decimal("75.00")
    assert expense.category.name == "Utilities"
    audit = AuditLog.objects.get(
        entity_type="finance.Expense", entity_id=str(expense.pk), action=AuditLog.Action.UPDATE
    )
    assert audit.before["amount"] == "50.00"
    assert audit.after["amount"] == "75.00"


@pytest.mark.django_db
def test_expenses_cannot_be_deleted(owner):
    expense = create_expense(
        expense_date=timezone.localdate(),
        category=_category(),
        amount=Decimal("10.00"),
        actor=owner,
    )

    with pytest.raises(FinanceError):
        expense.delete()
    assert Expense.objects.filter(pk=expense.pk).exists()


@pytest.mark.django_db
def test_parts_expense_conflict_detects_business_parts(job_creator):
    job = job_creator(scheduled_start=None)
    JobPart.objects.create(
        job=job,
        part_name="Compressor",
        quantity=Decimal("1"),
        purchaser=JobPart.Purchaser.BUSINESS,
        actual_unit_price=Decimal("4500.00"),
    )

    assert parts_expense_conflict(job, _category("Parts & Materials")) is True
    assert parts_expense_conflict(job, _category("Transport")) is False
    assert parts_expense_conflict(None, _category("Parts & Materials")) is False


@pytest.mark.django_db
def test_owner_can_create_expense_via_form(owner_client, owner):
    response = owner_client.post(
        reverse("finance:expense_create"),
        {
            "expense_date": timezone.localdate().isoformat(),
            "category": _category().pk,
            "amount": "300.00",
            "method": "cash",
            "paid_to": "Vendor",
            "description": "Office rent share",
        },
    )

    assert response.status_code == 302
    expense = Expense.objects.get()
    assert expense.amount == Decimal("300.00")
    assert expense.recorded_by == owner


@pytest.mark.django_db
def test_expense_list_filters_by_scope(owner_client, owner, job_creator):
    job = job_creator(scheduled_start=None)
    create_expense(
        expense_date=timezone.localdate(),
        category=_category(),
        amount=Decimal("40.00"),
        actor=owner,
    )
    create_expense(
        expense_date=timezone.localdate(),
        category=_category("Parts & Materials"),
        amount=Decimal("60.00"),
        job=job,
        actor=owner,
    )

    response = owner_client.get(LIST_URL, {"scope": "direct"})
    assert response.status_code == 200
    assert b"60.00" in response.content
    assert b"40.00" not in response.content

    response = owner_client.get(LIST_URL, {"scope": "operating"})
    assert b"40.00" in response.content
    assert b"60.00" not in response.content


@pytest.mark.django_db
def test_expense_category_crud_is_audited(owner_client):
    response = owner_client.get(reverse("finance:expense_category_list"))
    assert response.status_code == 200
    assert b"Transport" in response.content

    response = owner_client.post(
        reverse("finance:expense_category_create"),
        {"name": "Vehicle", "is_active": "on", "sort_order": "90"},
    )

    assert response.status_code == 302
    category = ExpenseCategory.objects.get(name="Vehicle")
    assert AuditLog.objects.filter(
        entity_type="finance.ExpenseCategory", entity_id=str(category.pk)
    ).exists()

    response = owner_client.post(
        reverse("finance:expense_category_edit", args=[category.pk]),
        {"name": "Vehicle costs", "is_active": "on", "sort_order": "95"},
    )
    assert response.status_code == 302
    category.refresh_from_db()
    assert category.name == "Vehicle costs"


@pytest.mark.django_db
def test_technician_cannot_access_expenses(tech_client):
    assert tech_client.get(LIST_URL).status_code == 403
    assert tech_client.get(reverse("finance:summary")).status_code == 403


def test_bengali_catalog_covers_expense_strings():
    from django.utils import translation
    from django.utils.translation import gettext

    with translation.override("bn"):
        for source in ["Expenses", "Financial summary", "Net profit", "Invoiced revenue"]:
            assert gettext(source) != source, source
