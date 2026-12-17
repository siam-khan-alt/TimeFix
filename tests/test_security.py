from __future__ import annotations

import pytest
from django.urls import reverse

from apps.core.middleware import CONTENT_SECURITY_POLICY

OWNER_ONLY_URLS = [
    "business_settings",
    "employee_list",
    "user_list",
    "audit_list",
    "catalog:service_settings",
    "finance:quotation_list",
    "finance:invoice_list",
    "finance:expense_list",
    "finance:expense_category_list",
    "finance:summary",
    "followups:list",
    "followups:complaint_list",
    "equipment:list",
    "maintenance:list",
    "reports:overview",
]


@pytest.mark.django_db
def test_security_headers_on_application_pages(owner_client):
    response = owner_client.get(reverse("dashboard"))

    assert response.status_code == 200
    assert response["Content-Security-Policy"] == CONTENT_SECURITY_POLICY
    assert "script-src 'self'" in response["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in response["Content-Security-Policy"]
    assert response["Referrer-Policy"] == "same-origin"
    assert response["Permissions-Policy"].startswith("camera=()")
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["X-Frame-Options"] == "DENY"


@pytest.mark.django_db
def test_authenticated_pages_are_never_cached(owner_client):
    response = owner_client.get(reverse("dashboard"))
    assert "no-store" in response["Cache-Control"]
    assert response["Pragma"] == "no-cache"


@pytest.mark.django_db
def test_admin_is_exempt_from_the_strict_csp():
    from django.test import Client

    response = Client().get("/admin/login/")
    assert response.status_code == 200
    assert "Content-Security-Policy" not in response


@pytest.mark.django_db
@pytest.mark.parametrize("url_name", OWNER_ONLY_URLS)
def test_technicians_cannot_open_owner_pages(tech_client, url_name):
    response = tech_client.get(reverse(url_name))
    assert response.status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize("url_name", OWNER_ONLY_URLS)
def test_anonymous_users_are_redirected_from_owner_pages(url_name):
    from django.test import Client

    response = Client().get(reverse(url_name))
    assert response.status_code == 302
    assert reverse("login") in response["Location"]


@pytest.mark.django_db
def test_health_endpoint_stays_public(client):
    response = client.get("/healthz")
    assert response.status_code == 200
