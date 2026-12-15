from __future__ import annotations

from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.finance.models import ExpenseCategory
from apps.finance.services.expenses import create_expense
from apps.finance.services.invoices import generate_draft_invoice, issue_invoice
from apps.followups.services import create_follow_up

pytestmark = pytest.mark.django_db


def _query_count(client, url: str) -> int:
    with CaptureQueriesContext(connection) as context:
        response = client.get(url)
    assert response.status_code == 200
    return len(context.captured_queries)


def _assert_flat(owner_client, url: str, seed, *, rows: int = 6) -> None:
    seed()
    single = _query_count(owner_client, url)
    for _ in range(rows - 1):
        seed()
    many = _query_count(owner_client, url)
    assert many == single, f"{url} scales with rows: {single} -> {many}"


def test_job_list_queries_do_not_grow_with_rows(owner_client, job_creator):
    _assert_flat(
        owner_client,
        reverse("jobs:list"),
        lambda: job_creator(scheduled_start=None),
    )


def test_invoice_list_queries_do_not_grow_with_rows(owner_client, owner, job_creator):
    def seed():
        job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
        issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)

    _assert_flat(owner_client, reverse("finance:invoice_list"), seed)


def test_followup_list_queries_do_not_grow_with_rows(owner_client, owner, customer):
    def seed():
        create_follow_up(customer=customer, due_date=timezone.localdate(), actor=owner)

    _assert_flat(owner_client, reverse("followups:list"), seed)


def test_expense_list_queries_do_not_grow_with_rows(owner_client, owner):
    category = ExpenseCategory.objects.get(name="Transport")

    def seed():
        create_expense(
            expense_date=timezone.localdate(),
            category=category,
            amount=Decimal("10.00"),
            actor=owner,
        )

    _assert_flat(owner_client, reverse("finance:expense_list"), seed)
