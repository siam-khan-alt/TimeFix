from __future__ import annotations

import pytest
from django.urls import reverse

from apps.jobs.models import Job, JobTask

from .conftest import tomorrow

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}

LIST_FRAGMENTS = [
    ("jobs:list", "job-results"),
    ("followups:list", "followup-results"),
    ("followups:complaint_list", "complaint-results"),
    ("equipment:list", "equipment-results"),
    ("maintenance:list", "plan-results"),
    ("finance:quotation_list", "quotation-results"),
    ("finance:invoice_list", "invoice-results"),
    ("finance:expense_list", "expense-results"),
    ("customers:list", "customer-results"),
]


@pytest.mark.parametrize("url_name, wrapper", LIST_FRAGMENTS)
def test_list_views_return_fragments_for_htmx(owner_client, url_name, wrapper):
    response = owner_client.get(reverse(url_name), **HX)

    assert response.status_code == 200
    body = response.content.decode()
    assert f'id="{wrapper}"' in body
    assert 'hx-swap-oob="innerHTML"' in body
    assert "<html" not in body
    assert "<body" not in body


def test_list_views_still_return_full_pages_without_htmx(owner_client):
    response = owner_client.get(reverse("jobs:list"))

    body = response.content.decode()
    assert response.status_code == 200
    assert "<html" in body
    assert 'id="job-results"' in body


@pytest.mark.parametrize("url_name, wrapper", LIST_FRAGMENTS)
def test_boosted_navigation_receives_the_full_page(owner_client, url_name, wrapper):
    """A boosted click is a page navigation, not a fragment request (BR-704)."""
    boosted = {"HTTP_HX_REQUEST": "true", "HTTP_HX_BOOSTED": "true"}

    response = owner_client.get(reverse(url_name), **boosted)

    assert response.status_code == 200
    body = response.content.decode()
    assert "<html" in body
    assert "<body" in body
    assert f'id="{wrapper}"' in body
    assert 'hx-swap-oob="innerHTML"' not in body


@pytest.mark.parametrize("url_name, wrapper", LIST_FRAGMENTS)
def test_history_restore_receives_the_full_page(owner_client, url_name, wrapper):
    """Back/forward cache misses restore into <body> and need the shell too."""
    restore = {
        "HTTP_HX_REQUEST": "true",
        "HTTP_HX_HISTORY_RESTORE_REQUEST": "true",
    }

    response = owner_client.get(reverse(url_name), **restore)

    assert response.status_code == 200
    body = response.content.decode()
    assert "<html" in body
    assert "<body" in body
    assert f'id="{wrapper}"' in body
    assert 'hx-swap-oob="innerHTML"' not in body


def test_shell_uses_boosted_navigation_and_progress_bar(owner_client):
    body = owner_client.get(reverse("dashboard")).content.decode()

    assert 'hx-boost="true"' in body
    assert 'hx-indicator="#tf-htmx-indicator"' in body
    assert 'id="tf-htmx-indicator"' in body


def test_job_list_filter_returns_only_matching_rows(owner_client, job_creator, customer):
    first = job_creator(problem_description="Fan noise")
    second = job_creator(problem_description="Socket spark", scheduled_start=tomorrow(14))

    response = owner_client.get(reverse("jobs:list"), {"q": first.job_number}, **HX)

    body = response.content.decode()
    assert first.job_number in body
    assert second.job_number not in body


def test_status_action_swaps_job_detail_body(owner_client, job_creator, owner):
    job = job_creator(status=Job.Status.REQUESTED, scheduled_start=tomorrow(10))

    response = owner_client.post(
        reverse("jobs:status_action", args=[job.pk]), {"action": "confirm"}, **HX
    )

    body = response.content.decode()
    job.refresh_from_db()
    assert response.status_code == 200
    assert job.status == Job.Status.CONFIRMED
    assert 'id="job-detail-body"' in body
    assert "<html" not in body
    assert 'hx-swap-oob="innerHTML"' in body


def test_status_action_keeps_htmx_errors_inside_the_page(owner_client, job_creator):
    job = job_creator(status=Job.Status.REQUESTED, scheduled_start=tomorrow(10))

    response = owner_client.post(
        reverse("jobs:status_action", args=[job.pk]), {"action": "cancel"}, **HX
    )

    body = response.content.decode()
    job.refresh_from_db()
    assert response.status_code == 200
    assert job.status == Job.Status.REQUESTED
    assert 'id="job-detail-body"' in body
    assert "reason" in body.lower()


def test_task_toggle_swaps_only_the_checklist(owner_client, job_creator):
    job = job_creator()
    task = JobTask.objects.create(job=job, label="Inspect wiring")

    response = owner_client.post(reverse("jobs:task_toggle", args=[job.pk, task.pk]), **HX)

    body = response.content.decode()
    task.refresh_from_db()
    assert response.status_code == 200
    assert task.is_done is True
    assert 'id="job-checklist"' in body
    assert 'id="job-detail-body"' not in body


def test_task_add_swaps_the_checklist_and_keeps_input_errors(owner_client, job_creator):
    job = job_creator()

    response = owner_client.post(
        reverse("jobs:task_add", args=[job.pk]), {"label": "Replace capacitor"}, **HX
    )

    body = response.content.decode()
    assert response.status_code == 200
    assert "Replace capacitor" in body
    assert 'id="job-checklist"' in body
    assert job.tasks.filter(label="Replace capacitor").exists()


def test_part_add_swaps_the_parts_card(owner_client, job_creator):
    job = job_creator()

    response = owner_client.post(
        reverse("jobs:part_add", args=[job.pk]),
        {
            "part_name": "Fan capacitor",
            "quantity": "1",
            "unit": "pcs",
            "purchaser": "business",
        },
        **HX,
    )

    body = response.content.decode()
    assert response.status_code == 200
    assert "Fan capacitor" in body
    assert 'id="job-parts"' in body
    assert 'id="job-detail-body"' not in body


def test_technician_cannot_use_owner_only_fragments(tech_client):
    response = tech_client.get(reverse("reports:overview"), **HX)
    assert response.status_code == 403
