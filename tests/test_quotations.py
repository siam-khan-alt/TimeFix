from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.finance.models import Quotation
from apps.finance.services.exceptions import FinanceError
from apps.finance.services.quotations import (
    create_quotation,
    recalculate,
    replace_lines,
    set_status,
)

LIST_URL = reverse("finance:quotation_list")
CREATE_URL = reverse("finance:quotation_create")


def _payload(customer, **overrides):
    data = {
        "customer": customer.pk,
        "issue_date": timezone.localdate().isoformat(),
        "valid_until": (timezone.localdate() + timedelta(days=14)).isoformat(),
        "discount_amount": "0.00",
        "notes": "Thanks for your business.",
        "terms": "50% advance.",
        "lines-TOTAL_FORMS": "2",
        "lines-INITIAL_FORMS": "0",
        "lines-MIN_NUM_FORMS": "0",
        "lines-MAX_NUM_FORMS": "1000",
        "lines-0-description": "AC servicing",
        "lines-0-quantity": "2",
        "lines-0-unit_price": "1250.00",
        "lines-1-description": "Gas refill",
        "lines-1-quantity": "1",
        "lines-1-unit_price": "350.00",
        "lines-2-description": "",
        "lines-2-quantity": "",
        "lines-2-unit_price": "",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
def test_quotation_list_renders_for_owner(owner_client):
    response = owner_client.get(LIST_URL)
    assert response.status_code == 200
    assert b"Quotations" in response.content


@pytest.mark.django_db
def test_quotation_create_makes_lines_and_totals(owner_client, customer):
    response = owner_client.post(CREATE_URL, _payload(customer))
    assert response.status_code == 302
    quotation = Quotation.objects.get()
    assert quotation.number.startswith("QTN-")
    assert quotation.status == Quotation.Status.DRAFT
    assert quotation.customer == customer
    assert quotation.lines.count() == 2
    assert quotation.subtotal == Decimal("2850.00")
    assert quotation.total_amount == Decimal("2850.00")
    assert quotation.lines.first().line_total == Decimal("2500.00")
    assert AuditLog.objects.filter(entity_type="finance.Quotation").count() == 1


@pytest.mark.django_db
def test_quotation_discount_is_applied(owner_client, customer):
    response = owner_client.post(CREATE_URL, _payload(customer, discount_amount="100.00"))
    assert response.status_code == 302
    quotation = Quotation.objects.get()
    assert quotation.subtotal == Decimal("2850.00")
    assert quotation.discount_amount == Decimal("100.00")
    assert quotation.total_amount == Decimal("2750.00")


@pytest.mark.django_db
def test_quotation_discount_above_subtotal_is_rejected(owner_client, customer):
    response = owner_client.post(CREATE_URL, _payload(customer, discount_amount="5000.00"))
    assert response.status_code == 200
    assert Quotation.objects.count() == 0
    assert b"Discount cannot be greater than the subtotal" in response.content


@pytest.mark.django_db
def test_quotation_line_rounding_half_up(owner_client, customer):
    payload = _payload(
        customer,
        **{
            "lines-TOTAL_FORMS": "1",
            "lines-0-description": "Fractional quantity",
            "lines-0-quantity": "1.5",
            "lines-0-unit_price": "10.01",
        },
    )
    response = owner_client.post(CREATE_URL, payload)
    assert response.status_code == 302
    line = Quotation.objects.get().lines.get()
    # 1.5 × 10.01 = 15.015 → 15.02 (ROUND_HALF_UP)
    assert line.line_total == Decimal("15.02")


@pytest.mark.django_db
def test_quotation_edit_replaces_lines(owner_client, customer):
    create_response = owner_client.post(CREATE_URL, _payload(customer))
    assert create_response.status_code == 302
    quotation = Quotation.objects.get()
    edit_url = reverse("finance:quotation_edit", args=[quotation.pk])
    payload = _payload(
        customer,
        **{
            "lines-TOTAL_FORMS": "1",
            "lines-0-description": "Diagnosis",
            "lines-0-quantity": "1",
            "lines-0-unit_price": "500.00",
            "lines-1-description": "",
            "lines-1-quantity": "",
            "lines-1-unit_price": "",
        },
    )
    response = owner_client.post(edit_url, payload)
    assert response.status_code == 302
    assert quotation.lines.count() == 1
    assert quotation.lines.get().description == "Diagnosis"
    quotation.refresh_from_db()
    assert quotation.total_amount == Decimal("500.00")


@pytest.mark.django_db
def test_quotation_job_must_belong_to_customer(owner_client, customer, job_creator):
    other_customer = type(customer).objects.create(name="Other Customer", phone="01922222222")
    job = job_creator(scheduled_start=None)
    response = owner_client.post(
        CREATE_URL,
        _payload(other_customer, job=job.pk),
    )
    assert response.status_code == 200
    assert Quotation.objects.count() == 0
    assert b"does not belong to this customer" in response.content


@pytest.mark.django_db
def test_status_transitions(owner_client, customer):
    quotation = create_quotation(customer=customer, actor=customer.created_by)
    set_status(quotation, Quotation.Status.SENT)
    assert quotation.status == Quotation.Status.SENT

    set_status(quotation, Quotation.Status.ACCEPTED)
    quotation.refresh_from_db()
    assert quotation.status == Quotation.Status.ACCEPTED
    with pytest.raises(FinanceError):
        set_status(quotation, Quotation.Status.DRAFT)


@pytest.mark.django_db
def test_accepted_quotation_cannot_be_edited(owner_client, customer):
    quotation = create_quotation(customer=customer)
    set_status(quotation, Quotation.Status.ACCEPTED)
    url = reverse("finance:quotation_edit", args=[quotation.pk])
    response = owner_client.get(url)
    assert response.status_code == 302
    assert response.url == reverse("finance:quotation_detail", args=[quotation.pk])


@pytest.mark.django_db
def test_status_view_updates_and_audits(owner_client, customer):
    quotation = create_quotation(customer=customer)
    url = reverse("finance:quotation_status", args=[quotation.pk, "sent"])
    response = owner_client.post(url)
    assert response.status_code == 302
    quotation.refresh_from_db()
    assert quotation.status == Quotation.Status.SENT
    assert (
        AuditLog.objects.filter(
            entity_type="finance.Quotation", entity_id=str(quotation.pk)
        ).count()
        == 2
    )


@pytest.mark.django_db
def test_technician_cannot_access_quotations(tech_client):
    response = tech_client.get(LIST_URL)
    assert response.status_code == 403


@pytest.mark.django_db
def test_anonymous_user_is_redirected(client):
    response = client.get(LIST_URL)
    assert response.status_code == 302
    assert reverse("login") in response.url


@pytest.mark.django_db
def test_recalculate_rejects_negative_discount(customer):
    quotation = create_quotation(customer=customer)
    replace_lines(
        quotation,
        [{"description": "Service", "quantity": Decimal("1"), "unit_price": Decimal("100")}],
    )
    quotation.discount_amount = Decimal("-1")
    with pytest.raises(FinanceError):
        recalculate(quotation)


@pytest.mark.django_db
def test_list_filters_by_status_and_customer(owner_client, customer):
    first = create_quotation(customer=customer)
    set_status(first, Quotation.Status.ACCEPTED)
    create_quotation(customer=customer)

    response = owner_client.get(LIST_URL, {"status": "accepted"})
    assert response.status_code == 200
    assert response.content.count(b"QTN-") >= 1
    assert first.number.encode() in response.content

    response = owner_client.get(LIST_URL, {"customer": str(customer.pk)})
    assert response.status_code == 200
    assert b"No quotations match these filters." not in response.content


@pytest.mark.django_db
def test_quotation_past_valid_date_filter_and_badge(owner_client, customer):
    expired = create_quotation(
        customer=customer,
        issue_date=timezone.localdate() - timedelta(days=30),
        valid_until=timezone.localdate() - timedelta(days=1),
    )
    current = create_quotation(
        customer=customer,
        issue_date=timezone.localdate(),
        valid_until=timezone.localdate() + timedelta(days=5),
    )

    response = owner_client.get(LIST_URL, {"status": "past_valid"})
    body = response.content.decode()
    assert response.status_code == 200
    assert expired.number in body
    assert current.number not in body

    detail = owner_client.get(reverse("finance:quotation_detail", args=[expired.pk]))
    assert detail.status_code == 200
    assert "Past valid date" in detail.content.decode()


@pytest.mark.django_db
def test_accepted_quotation_offers_prefilled_job(owner_client, customer, service_module, address):
    quotation = create_quotation(
        customer=customer,
        issue_date=timezone.localdate(),
        valid_until=timezone.localdate() + timedelta(days=7),
        notes="",
        terms="Pay after service.",
        discount_amount=Decimal("100.00"),
        lines=[
            {
                "description": "AC servicing",
                "quantity": Decimal("2"),
                "unit_price": Decimal("1250.00"),
            },
            {
                "description": "Gas refill",
                "quantity": Decimal("1"),
                "unit_price": Decimal("350.00"),
            },
        ],
    )
    set_status(quotation, Quotation.Status.ACCEPTED)

    detail = owner_client.get(reverse("finance:quotation_detail", args=[quotation.pk]))
    assert detail.status_code == 200
    assert "Create job from quotation" in detail.content.decode()

    create_url = reverse("jobs:create")
    prefill = owner_client.get(create_url, {"quotation": quotation.pk})
    assert prefill.status_code == 200
    form = prefill.context["form"]
    assert form.initial["customer"] == customer.pk
    assert str(form.initial["labor_charge"]) == "2850.00"
    assert str(form.initial["discount_amount"]) == "100.00"
    assert "AC servicing" in form.initial["problem_description"]
    assert prefill.context["source_quotation_id"] == quotation.pk

    from apps.jobs.models import Job

    from .conftest import tomorrow

    payload = {
        "quotation": str(quotation.pk),
        "customer": str(customer.pk),
        "service_module": str(service_module.pk),
        "problem_description": form.initial["problem_description"],
        "source": Job.Source.PHONE,
        "priority": Job.Priority.NORMAL,
        "scheduled_start": tomorrow(10).strftime("%Y-%m-%dT%H:%M"),
        "estimated_duration_minutes": "120",
        "status": Job.Status.CONFIRMED,
        "labor_charge": "2850.00",
        "other_charge": "0.00",
        "discount_amount": "100.00",
        "customer_visible_notes": "Pay after service.",
        "internal_notes": form.initial["internal_notes"],
    }
    response = owner_client.post(create_url, payload)
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.labor_charge == Decimal("2850.00")
    assert job.discount_amount == Decimal("100.00")
    quotation.refresh_from_db()
    assert quotation.job_id == job.pk
    assert (
        AuditLog.objects.filter(
            entity_type="finance.Quotation", entity_id=str(quotation.pk)
        ).count()
        >= 2
    )
