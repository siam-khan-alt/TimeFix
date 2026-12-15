from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.finance.models import ExpenseCategory, Invoice
from apps.finance.services.expenses import create_expense
from apps.finance.services.invoices import (
    generate_draft_invoice,
    issue_invoice,
    record_payment,
    record_refund,
    void_invoice,
)
from apps.finance.services.reports import (
    expense_breakdown,
    invoice_period_jobs,
    job_profit,
    period_summary,
    receivables,
)
from apps.jobs.models import JobPart

SUMMARY_URL = reverse("finance:summary")


def _category(name: str) -> ExpenseCategory:
    return ExpenseCategory.objects.get(name=name)


def _issued_job(job_creator, owner, *, labor="1000.00", parts=None, expenses=None):
    job = job_creator(scheduled_start=None, labor_charge=Decimal(labor))
    for part in parts or []:
        JobPart.objects.create(job=job, **part)
    invoice = issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)
    for expense in expenses or []:
        create_expense(
            expense_date=expense.pop("expense_date", timezone.localdate()),
            category=_category(expense.pop("category", "Parts & Materials")),
            job=job,
            actor=owner,
            **expense,
        )
    return job, invoice


def _business_part(cost="300.00", price="500.00", quantity="1", **extra):
    return {
        "part_name": "Compressor",
        "quantity": Decimal(quantity),
        "purchaser": JobPart.Purchaser.BUSINESS,
        "actual_unit_price": Decimal(cost) if cost is not None else None,
        "customer_unit_price": Decimal(price),
        **extra,
    }


@pytest.mark.django_db
def test_period_summary_uses_documented_formulas(job_creator, owner):
    job, invoice = _issued_job(
        job_creator,
        owner,
        parts=[_business_part()],
        expenses=[{"amount": Decimal("100.00"), "description": "Hired helper"}],
    )
    create_expense(
        expense_date=timezone.localdate(),
        category=_category("Transport"),
        amount=Decimal("200.00"),
        actor=owner,
    )

    today = timezone.localdate()
    summary = period_summary(today, today)

    assert summary.invoiced_revenue == Decimal("1500.00")
    assert summary.invoice_count == 1
    assert summary.refunds == Decimal("0.00")
    assert summary.net_revenue == Decimal("1500.00")
    assert summary.payments_received == Decimal("0.00")
    assert summary.cash_collected == Decimal("0.00")
    assert summary.direct_parts_cost == Decimal("300.00")
    assert summary.direct_job_expenses == Decimal("100.00")
    assert summary.direct_costs == Decimal("400.00")
    assert summary.operating_expenses == Decimal("200.00")
    assert summary.gross_profit == Decimal("1100.00")
    assert summary.net_profit == Decimal("900.00")
    assert summary.receivables == Decimal("1500.00")

    rows = {row.category.name: row for row in expense_breakdown(today, today)}
    assert rows["Parts & Materials"].direct == Decimal("100.00")
    assert rows["Parts & Materials"].operating == Decimal("0.00")
    assert rows["Transport"].operating == Decimal("200.00")
    assert rows["Transport"].total == Decimal("200.00")

    profits = invoice_period_jobs(today, today)
    assert len(profits) == 1
    assert profits[0].invoice == invoice
    assert profits[0].gross_profit == Decimal("1100.00")


@pytest.mark.django_db
def test_customer_purchased_parts_never_affect_money(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("1000.00"))
    JobPart.objects.create(
        job=job,
        part_name="Customer gas cylinder",
        quantity=Decimal("1"),
        purchaser=JobPart.Purchaser.CUSTOMER,
        estimated_unit_price=Decimal("900.00"),
    )
    issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)

    today = timezone.localdate()
    summary = period_summary(today, today)
    assert summary.invoiced_revenue == Decimal("1000.00")
    assert summary.direct_costs == Decimal("0.00")


@pytest.mark.django_db
def test_payments_and_refunds_move_cash_and_balance(job_creator, owner):
    _job, invoice = _issued_job(job_creator, owner)
    record_payment(invoice, amount=Decimal("400.00"), actor=owner)
    record_refund(invoice, amount=Decimal("100.00"), actor=owner)

    today = timezone.localdate()
    summary = period_summary(today, today)

    assert summary.payments_received == Decimal("400.00")
    assert summary.refunds == Decimal("100.00")
    assert summary.net_revenue == Decimal("900.00")
    assert summary.cash_collected == Decimal("300.00")
    assert summary.receivables == Decimal("700.00")


@pytest.mark.django_db
def test_void_invoice_is_excluded_from_revenue_and_costs(job_creator, owner):
    job, invoice = _issued_job(
        job_creator,
        owner,
        parts=[_business_part()],
        expenses=[{"amount": Decimal("100.00")}],
    )
    void_invoice(invoice, reason="Billed by mistake", actor=owner)
    invoice.refresh_from_db()
    assert invoice.status == Invoice.Status.VOID

    today = timezone.localdate()
    summary = period_summary(today, today)
    assert summary.invoiced_revenue == Decimal("0.00")
    assert summary.invoice_count == 0
    assert summary.direct_costs == Decimal("0.00")
    assert invoice_period_jobs(today, today) == []
    assert job_profit(job) is None


@pytest.mark.django_db
def test_job_linked_expense_follows_the_invoice_period(job_creator, owner):
    old_date = timezone.localdate() - timedelta(days=60)
    _issued_job(
        job_creator,
        owner,
        expenses=[{"amount": Decimal("80.00"), "expense_date": old_date}],
    )

    today = timezone.localdate()
    summary = period_summary(today, today)
    assert summary.direct_job_expenses == Decimal("80.00")

    # The old expense date keeps it out of the operating list for this period.
    rows = {row.category.name: row for row in expense_breakdown(today, today)}
    assert rows["Parts & Materials"].direct == Decimal("80.00")


@pytest.mark.django_db
def test_actual_part_cost_wins_and_estimate_is_the_fallback(job_creator, owner):
    _issued_job(
        job_creator,
        owner,
        parts=[
            _business_part(cost="300.00", price="500.00"),
            {
                "part_name": "Copper pipe",
                "quantity": Decimal("2"),
                "purchaser": JobPart.Purchaser.BUSINESS,
                "estimated_unit_price": Decimal("250.00"),
                "customer_unit_price": Decimal("0.00"),
            },
        ],
    )

    today = timezone.localdate()
    summary = period_summary(today, today)
    assert summary.direct_parts_cost == Decimal("800.00")


@pytest.mark.django_db
def test_part_lines_are_rounded_per_line(job_creator, owner):
    _issued_job(
        job_creator,
        owner,
        parts=[
            {
                "part_name": "Wire",
                "quantity": Decimal("2.5"),
                "purchaser": JobPart.Purchaser.BUSINESS,
                "actual_unit_price": Decimal("3.33"),
                "customer_unit_price": Decimal("0.00"),
            }
        ],
    )

    today = timezone.localdate()
    summary = period_summary(today, today)
    assert summary.direct_parts_cost == Decimal("8.33")


@pytest.mark.django_db
def test_job_profit_requires_an_issued_invoice(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("500.00"))
    JobPart.objects.create(
        job=job,
        part_name="Relay",
        quantity=Decimal("1"),
        purchaser=JobPart.Purchaser.BUSINESS,
        actual_unit_price=Decimal("100.00"),
        customer_unit_price=Decimal("200.00"),
    )

    assert job_profit(job) is None
    invoice = issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)

    profit = job_profit(job)
    assert profit is not None
    assert profit.invoice == invoice
    assert profit.revenue == Decimal("700.00")
    assert profit.direct_cost == Decimal("100.00")
    assert profit.gross_profit == Decimal("600.00")


@pytest.mark.django_db
def test_receivables_ignores_draft_invoices(job_creator, owner):
    job = job_creator(scheduled_start=None, labor_charge=Decimal("1000.00"))
    invoice = generate_draft_invoice(job, actor=owner)
    assert receivables() == Decimal("0.00")

    issue_invoice(invoice, actor=owner)
    assert receivables() == Decimal("1000.00")

    record_payment(invoice, amount=Decimal("250.00"), actor=owner)
    assert receivables() == Decimal("750.00")


@pytest.mark.django_db
def test_summary_page_renders_period_totals(owner_client, job_creator, owner):
    _issued_job(job_creator, owner, parts=[_business_part()])
    create_expense(
        expense_date=timezone.localdate(),
        category=_category("Rent"),
        amount=Decimal("150.00"),
        actor=owner,
    )

    response = owner_client.get(SUMMARY_URL, {"period": "this_month"})
    assert response.status_code == 200
    assert b"Invoiced revenue" in response.content
    assert b"Net profit" in response.content
    assert b"1500.00" in response.content
    assert b"150.00" in response.content

    response = owner_client.get(SUMMARY_URL, {"start": "2020-01-01", "end": "2020-01-31"})
    assert response.status_code == 200
    assert b"No issued invoices in this period." in response.content


@pytest.mark.django_db
def test_invoice_period_jobs_cost_queries_stay_flat(
    job_creator, owner, django_assert_num_queries
):
    """Ten invoices must not cost ten round-trips (regression: per-row lookups)."""
    for _index in range(10):
        _issued_job(
            job_creator,
            owner,
            labor="500.00",
            parts=[_business_part()],
            expenses=[{"amount": Decimal("10.00")}],
        )

    today = timezone.localdate()
    with django_assert_num_queries(4):
        rows = invoice_period_jobs(today, today, limit=10)

    assert len(rows) == 10
    assert rows[0].gross_profit == Decimal("690.00")


@pytest.mark.django_db
def test_period_summary_rejects_inverted_dates():
    today = timezone.localdate()
    with pytest.raises(ValueError):
        period_summary(today, today - timedelta(days=1))
