import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse


@pytest.mark.django_db
def test_healthz_returns_ok(client: Client):
    response = client.get(reverse("healthz"))
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert "version" in response.json()


def test_root_redirects_anonymous_to_login(client: Client):
    response = client.get("/")
    assert response.status_code == 302
    assert reverse("login") in response.url


def test_login_page_renders(client: Client):
    response = client.get(reverse("login"))
    assert response.status_code == 200
    assert b"TimeFix" in response.content


@override_settings(DEBUG=False)
@pytest.mark.django_db
def test_custom_404_page(client: Client):
    response = client.get("/this-page-does-not-exist")
    assert response.status_code == 404
    assert b"Page not found" in response.content


@pytest.mark.django_db
def test_custom_user_normalizes_phone_and_hashes_password():
    User = get_user_model()
    user = User.objects.create_user(
        phone="+880 1712-345678",
        full_name="Owner",
        password="a-secure-password-123",
        role=User.Role.OWNER,
    )
    assert user.phone == "+8801712345678"
    assert user.full_name == "Owner"
    assert user.role == User.Role.OWNER
    assert user.check_password("a-secure-password-123")
    assert user.USERNAME_FIELD == "phone"


@pytest.mark.django_db
def test_superuser_creation_sets_owner_and_staff_flags():
    User = get_user_model()
    user = User.objects.create_superuser(
        phone="01712345678",
        full_name="Owner",
        password="a-secure-password-123",
    )
    assert user.is_staff is True
    assert user.is_superuser is True
    assert user.role == User.Role.OWNER


@pytest.mark.django_db
def test_admin_user_changelist_loads_for_owner(client: Client):
    User = get_user_model()
    owner = User.objects.create_superuser(
        phone="01712345679",
        full_name="Owner",
        password="a-secure-password-123",
    )
    client.force_login(owner)
    response = client.get(reverse("admin:core_user_changelist"))
    assert response.status_code == 200
    assert b"Owner" in response.content
