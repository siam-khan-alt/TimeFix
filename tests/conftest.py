from __future__ import annotations

import os

# Settings detect pytest automatically, but setting these explicitly keeps the
# test environment independent of how the suite is launched.
os.environ.setdefault("TESTING", "True")
os.environ.setdefault("DEBUG", "False")
os.environ.setdefault("LANGUAGE_CODE", "en")
os.environ.setdefault("ALLOWED_HOSTS", "testserver,localhost,127.0.0.1")

from datetime import datetime, time, timedelta  # noqa: E402

import pytest
from django.utils import timezone, translation

from apps.catalog.models import ServiceCatalogItem, ServiceModule
from apps.core.models import BusinessSettings, Employee, User
from apps.customers.models import Customer, CustomerAddress

PASSWORD = "test-password-12345"


@pytest.fixture(autouse=True)
def _english_messages():
    """Keep assertions deterministic; production ships Bengali by default."""
    translation.activate("en")
    yield
    translation.deactivate()


@pytest.fixture(autouse=True)
def _private_media_root(settings, tmp_path):
    """Keep attachment uploads out of the repository during tests."""
    settings.PRIVATE_MEDIA_ROOT = tmp_path / "private_media"


def aware(day, hour: int = 10, minute: int = 0):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


def tomorrow(hour: int = 10, minute: int = 0):
    return aware(timezone.localdate() + timedelta(days=1), hour, minute)


@pytest.fixture
def owner(db):
    return User.objects.create_superuser(
        phone="01700000001",
        full_name="Owner One",
        password=PASSWORD,
        language="en",
    )


@pytest.fixture
def technician_user(db):
    return User.objects.create_user(
        phone="01700000002",
        full_name="Tech One",
        password=PASSWORD,
        role=User.Role.TECHNICIAN,
        language="en",
    )


@pytest.fixture
def technician(db, technician_user):
    return Employee.objects.create(
        full_name="Tech One",
        phone="01700000002",
        user=technician_user,
        can_be_assigned_jobs=True,
    )


@pytest.fixture
def settings_obj(db):
    settings_obj = BusinessSettings.get_solo()
    settings_obj.business_name = "Test Electric"
    settings_obj.owner_name = "Owner One"
    settings_obj.daily_job_limit = 2
    settings_obj.buffer_minutes = 30
    settings_obj.default_job_duration_minutes = 120
    settings_obj.arrival_grace_minutes = 15
    settings_obj.save()
    return settings_obj


@pytest.fixture
def service_module(db):
    module, _created = ServiceModule.objects.get_or_create(
        code="electrical",
        defaults={"name": "Electrical", "sort_order": 1, "is_enabled": True},
    )
    module.is_enabled = True
    module.save()
    return module


@pytest.fixture
def catalog_item(db, service_module):
    return ServiceCatalogItem.objects.create(
        module=service_module,
        name="Fan repair",
        default_duration_minutes=120,
        default_labor_charge="500.00",
        default_warranty_days=30,
        is_active=True,
    )


@pytest.fixture
def customer(db, owner):
    return Customer.objects.create(
        name="Karim Ahmed",
        phone="01811111111",
        alt_phone="",
        created_by=owner,
    )


@pytest.fixture
def address(db, customer):
    return CustomerAddress.objects.create(
        customer=customer,
        label="Home",
        address_line="12/A Green Road",
        area="Dhanmondi",
        city="Dhaka",
        is_primary=True,
    )


@pytest.fixture
def second_address(db, customer):
    return CustomerAddress.objects.create(
        customer=customer,
        label="Office",
        address_line="45 Motijheel",
        area="Motijheel",
        city="Dhaka",
    )


@pytest.fixture
def job_creator(db, owner, customer, address):
    from apps.jobs.services.jobs import create_job

    def _create(**overrides):
        module = overrides.pop("service_module", ServiceModule.objects.get(code="electrical"))
        params = {
            "customer": customer,
            "service_module": module,
            "problem_description": "Fan not working",
            "actor": owner,
            "service_address": address,
            "scheduled_start": tomorrow(),
            "duration_minutes": 120,
        }
        params.update(overrides)
        return create_job(**params)

    return _create


@pytest.fixture
def owner_client(client, owner):
    client.force_login(owner)
    return client


@pytest.fixture
def tech_client(client, technician_user):
    client.force_login(technician_user)
    return client
