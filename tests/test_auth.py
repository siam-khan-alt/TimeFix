from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core.models import AuditLog, User

from .conftest import PASSWORD


@pytest.mark.django_db
def test_anonymous_root_redirects_to_login(client):
    response = client.get("/")
    assert response.status_code == 302
    assert reverse("login") in response.url


@pytest.mark.django_db
def test_login_with_phone_succeeds(owner, client):
    response = client.post(
        reverse("login"),
        {"username": "01700000001", "password": PASSWORD},
    )
    assert response.status_code == 302
    assert response.url == reverse("dashboard")
    assert client.session["_auth_user_id"] == str(owner.pk)


@pytest.mark.django_db
def test_login_failure_is_audited(owner, client):
    response = client.post(
        reverse("login"),
        {"username": "01700000001", "password": "wrong-password"},
    )
    assert response.status_code == 200
    assert AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED).count() == 1


@pytest.mark.django_db
def test_login_is_throttled_after_five_failures(owner, client):
    for _attempt in range(5):
        client.post(reverse("login"), {"username": "01700000001", "password": "wrong"})
    assert AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED).count() == 5

    response = client.post(
        reverse("login"),
        {"username": "01700000001", "password": PASSWORD},
    )
    assert response.status_code == 200
    assert "_auth_user_id" not in client.session
    assert b"Too many failed attempts" in response.content


@pytest.mark.django_db
def test_inactive_user_cannot_log_in(client):
    User.objects.create_user(
        phone="01700000003",
        full_name="Inactive",
        password=PASSWORD,
        is_active=False,
    )
    response = client.post(
        reverse("login"),
        {"username": "01700000003", "password": PASSWORD},
    )
    assert response.status_code == 200
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_demo_login_shortcut_is_hidden_when_disabled(client, settings):
    settings.DEBUG = True
    settings.DEMO_LOGIN = False
    response = client.get(reverse("login"))
    assert response.status_code == 200
    assert b"data-demo-login" not in response.content


@pytest.mark.django_db
def test_demo_login_shortcut_is_hidden_in_production(client, settings):
    settings.DEBUG = False
    settings.DEMO_LOGIN = True
    settings.DEMO_LOGIN_PHONE = "01700000001"
    settings.DEMO_LOGIN_PASSWORD = "DemoPass123"
    response = client.get(reverse("login"))
    assert response.status_code == 200
    assert b"data-demo-login" not in response.content


@pytest.mark.django_db
def test_demo_login_shortcut_renders_credentials_in_debug(client, settings):
    settings.DEBUG = True
    settings.DEMO_LOGIN = True
    settings.DEMO_LOGIN_PHONE = "01700000001"
    settings.DEMO_LOGIN_PASSWORD = "DemoPass123"
    response = client.get(reverse("login"))
    assert response.status_code == 200
    assert b"data-demo-login" in response.content
    assert b"01700000001" in response.content
    assert b"DemoPass123" in response.content


@pytest.mark.django_db
def test_authenticated_pages_are_never_cached(owner_client):
    response = owner_client.get(reverse("dashboard"))
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]


@pytest.mark.django_db
def test_password_change(owner, owner_client):
    response = owner_client.post(
        reverse("password_change"),
        {
            "old_password": PASSWORD,
            "new_password1": "brand-new-password-9876",
            "new_password2": "brand-new-password-9876",
        },
    )
    assert response.status_code == 302
    owner.refresh_from_db()
    assert owner.check_password("brand-new-password-9876")


@pytest.mark.django_db
def test_owner_can_reset_another_password(owner, owner_client):
    target = User.objects.create_user(
        phone="01700000004",
        full_name="Target Tech",
        password=PASSWORD,
        role=User.Role.TECHNICIAN,
    )
    response = owner_client.post(
        reverse("user_password_reset", args=[target.pk]),
        {
            "new_password1": "reset-password-1234",
            "new_password2": "reset-password-1234",
        },
    )
    assert response.status_code == 302
    target.refresh_from_db()
    assert target.check_password("reset-password-1234")
    assert AuditLog.objects.filter(
        action=AuditLog.Action.PERMISSION_CHANGE, entity_id=str(target.pk)
    ).exists()


@pytest.mark.django_db
def test_technician_cannot_open_owner_settings(technician_user, tech_client):
    response = tech_client.get(reverse("business_settings"))
    assert response.status_code == 403


@pytest.mark.django_db
def test_logout_requires_post(owner_client):
    assert owner_client.get(reverse("logout")).status_code == 405
    response = owner_client.post(reverse("logout"))
    assert response.status_code == 302
    assert response.url == reverse("login")
