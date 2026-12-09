from __future__ import annotations

from datetime import date

import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.core.models import AuditLog, BusinessSettings, DocumentSequence, User
from apps.core.services.numbering import next_number

pytestmark = pytest.mark.django_db


def test_business_settings_is_a_singleton(settings_obj):
    clone = BusinessSettings(business_name="Other")
    clone.save()
    assert BusinessSettings.objects.count() == 1
    assert BusinessSettings.objects.get().pk == 1


def test_settings_form_rejects_bad_working_hours(owner_client, settings_obj):
    response = owner_client.post(
        reverse("business_settings"),
        {
            "business_name": "Test Electric",
            "default_language": "bn",
            "default_theme": "system",
            "daily_job_limit": 2,
            "buffer_minutes": 30,
            "default_job_duration_minutes": 120,
            "working_hours_start": "20:00",
            "working_hours_end": "09:00",
            "arrival_grace_minutes": 15,
            "invoice_due_days": 0,
            "follow_up_default_days": 3,
        },
    )
    assert response.status_code == 200
    assert response.context["form"].errors["working_hours_end"]


def test_settings_save_is_audited(owner_client, settings_obj):
    response = owner_client.post(
        reverse("business_settings"),
        {
            "business_name": "New Name",
            "owner_name": "Owner One",
            "phone": "01700000001",
            "alt_phone": "",
            "email": "",
            "address": "",
            "default_language": "bn",
            "default_theme": "system",
            "daily_job_limit": 3,
            "buffer_minutes": 45,
            "default_job_duration_minutes": 90,
            "working_hours_start": "09:00",
            "working_hours_end": "20:00",
            "arrival_grace_minutes": 15,
            "invoice_due_days": 0,
            "follow_up_default_days": 3,
            "invoice_footer": "",
            "quotation_terms": "",
        },
    )
    assert response.status_code == 302
    settings_obj.refresh_from_db()
    assert settings_obj.business_name == "New Name"
    assert settings_obj.daily_job_limit == 3
    assert AuditLog.objects.filter(entity_type="core.BusinessSettings").exists()


def test_audit_log_is_append_only(owner):
    entry = AuditLog.objects.create(
        actor=owner, action=AuditLog.Action.UPDATE, entity_type="test", entity_id="1"
    )
    entry.reason = "changed"
    with pytest.raises(ValueError):
        entry.save()
    with pytest.raises(ValueError):
        entry.delete()


def test_document_sequence_is_continuous():
    first = next_number("test_scope", prefix="TST", width=5)
    second = next_number("test_scope", prefix="TST", width=5)
    assert first == "TST-00001"
    assert second == "TST-00002"


def test_document_sequence_is_annual():
    first = next_number("test_annual", prefix="ANN", annual=True, on_date=date(2026, 1, 2))
    second = next_number("test_annual", prefix="ANN", annual=True, on_date=date(2026, 5, 2))
    next_year = next_number("test_annual", prefix="ANN", annual=True, on_date=date(2027, 1, 2))
    assert first == "ANN-2026-0001"
    assert second == "ANN-2026-0002"
    assert next_year == "ANN-2027-0001"
    assert DocumentSequence.objects.count() == 2


def test_bootstrap_owner_command_creates_account_and_settings(settings_obj):
    call_command(
        "bootstrap_owner", phone="01711111111", name="Business Owner", password="strong-pass-123"
    )
    user = User.objects.get(phone="01711111111")
    assert user.is_superuser is True
    assert user.role == User.Role.OWNER
    assert user.employee.full_name == "Business Owner"
    settings_obj.refresh_from_db()
    assert settings_obj.owner_name == "Business Owner"
    assert settings_obj.phone == "01711111111"
