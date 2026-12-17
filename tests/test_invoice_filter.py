from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.finance.models import Invoice
from apps.finance.services.invoices import (
    generate_draft_invoice,
    issue_invoice,
    record_payment,
)

pytestmark = pytest.mark.django_db

URL = reverse("finance:invoice_list")


def _invoice(job_creator, owner, *, due_on, labor="500.00"):
    job = job_creator(scheduled_start=None, labor_charge=Decimal(labor))
    invoice = issue_invoice(generate_draft_invoice(job, actor=owner), actor=owner)
    Invoice.objects.filter(pk=invoice.pk).update(due_date=due_on)
    return invoice


def test_invoice_list_overdue_filter(owner_client, job_creator, owner):
    today = timezone.localdate()
    overdue = _invoice(job_creator, owner, due_on=today - timedelta(days=3))
    not_due = _invoice(job_creator, owner, due_on=today)
    paid = _invoice(job_creator, owner, due_on=today - timedelta(days=3))
    record_payment(paid, amount=Decimal("500.00"), actor=owner)

    response = owner_client.get(URL, {"status": "overdue"})
    body = response.content.decode()

    assert response.status_code == 200
    assert overdue.number in body
    assert not_due.number not in body
    assert paid.number not in body
