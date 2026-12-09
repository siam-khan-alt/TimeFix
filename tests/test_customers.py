from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core.models import AuditLog
from apps.customers.models import Customer, CustomerAddress
from apps.jobs.services.exceptions import WorkflowError


@pytest.mark.django_db
def test_customer_gets_sequential_code_and_normalized_phone(customer):
    assert customer.code.startswith("CUS-")
    assert customer.phone == "01811111111"
    other = Customer.objects.create(name="Rahim", phone="+880 1911-111111")
    assert other.phone == "+8801911111111"
    assert other.code != customer.code


@pytest.mark.django_db
def test_invalid_phone_is_rejected_by_form(owner_client):
    response = owner_client.post(
        reverse("customers:create"),
        {"name": "Bad Phone", "phone": "abc-def"},
    )
    assert response.status_code == 200
    assert response.context["form"].errors["phone"]


@pytest.mark.django_db
def test_duplicate_customer_requires_confirmation(owner_client, customer):
    response = owner_client.post(
        reverse("customers:create"),
        {"name": "Karim A.", "phone": customer.phone},
    )
    assert response.status_code == 200
    assert Customer.objects.filter(phone=customer.phone).count() == 1
    assert response.context["duplicates"]

    response = owner_client.post(
        reverse("customers:create"),
        {"name": "Karim A.", "phone": customer.phone, "confirm_duplicate": "on"},
    )
    assert response.status_code == 302
    assert Customer.objects.filter(phone=customer.phone).count() == 2


@pytest.mark.django_db
def test_customer_search_filters_by_name_and_status(owner_client, customer):
    archived = Customer.objects.create(name="Old Customer", phone="01999999999")
    archived.archive()

    response = owner_client.get(reverse("customers:list"), {"q": "Karim"})
    assert response.status_code == 200
    assert list(response.context["page_obj"]) == [customer]

    response = owner_client.get(reverse("customers:list"), {"status": "archived"})
    assert list(response.context["page_obj"]) == [archived]


@pytest.mark.django_db
def test_archive_and_restore_keep_the_record(owner_client, customer):
    response = owner_client.post(reverse("customers:archive", args=[customer.pk]))
    assert response.status_code == 302
    customer.refresh_from_db()
    assert customer.is_active is False
    assert customer.archived_at is not None
    assert AuditLog.objects.filter(entity_type="customers.Customer").exists()

    owner_client.post(reverse("customers:restore", args=[customer.pk]))
    customer.refresh_from_db()
    assert customer.is_active is True
    assert customer.archived_at is None


@pytest.mark.django_db
def test_archived_customer_cannot_receive_new_jobs(job_creator, customer):
    customer.archive()
    with pytest.raises(WorkflowError) as error:
        job_creator(customer=customer)
    assert "Archived customers" in str(error.value)


@pytest.mark.django_db
def test_new_primary_address_demotes_previous(customer, address):
    second = CustomerAddress.objects.create(
        customer=customer,
        label="Office",
        address_line="45 Motijheel",
        area="Motijheel",
        is_primary=True,
    )
    address.refresh_from_db()
    assert address.is_primary is False
    assert second.is_primary is True


@pytest.mark.django_db
def test_first_active_address_becomes_primary(customer):
    first = CustomerAddress.objects.create(
        customer=customer,
        address_line="1 First Lane",
        area="Mirpur",
        is_primary=False,
    )
    assert first.is_primary is True


@pytest.mark.django_db
def test_technician_cannot_manage_customers(tech_client, customer):
    assert tech_client.get(reverse("customers:list")).status_code == 403
    assert tech_client.get(reverse("customers:detail", args=[customer.pk])).status_code == 403


@pytest.mark.django_db
def test_address_form_adds_address(owner_client, customer):
    response = owner_client.post(
        reverse("customers:address_create", args=[customer.pk]),
        {
            "label": "Shop",
            "address_line": "9 New Market",
            "area": "New Market",
            "city": "Dhaka",
            "is_active": "on",
        },
    )
    assert response.status_code == 302
    assert customer.addresses.count() == 1
