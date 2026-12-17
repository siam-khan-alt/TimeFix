from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Employee
from apps.jobs.models import Job

from .conftest import tomorrow

pytestmark = pytest.mark.django_db

CALENDAR_URL = reverse("jobs:calendar")


def test_calendar_requires_login(client):
    response = client.get(CALENDAR_URL)
    assert response.status_code == 302


def test_calendar_shows_the_requested_week_only(owner_client, job_creator):
    this_week = job_creator(scheduled_start=tomorrow(10))
    next_month = job_creator(scheduled_start=tomorrow(10) + timedelta(days=30))
    this_day = timezone.localtime(this_week.scheduled_start).date()
    later_day = timezone.localtime(next_month.scheduled_start).date()

    response = owner_client.get(CALENDAR_URL, {"start": this_day.isoformat()})
    body = response.content.decode()

    assert response.status_code == 200
    assert this_week.job_number in body
    assert next_month.job_number not in body

    later = owner_client.get(CALENDAR_URL, {"start": later_day.isoformat()})
    assert next_month.job_number in later.content.decode()
    assert this_week.job_number not in later.content.decode()


def test_calendar_invalid_start_falls_back_to_this_week(owner_client):
    response = owner_client.get(CALENDAR_URL, {"start": "not-a-date"})
    assert response.status_code == 200


def test_calendar_hides_cancelled_jobs(owner_client, job_creator):
    job = job_creator(scheduled_start=tomorrow(10))
    Job.objects.filter(pk=job.pk).update(status=Job.Status.CANCELLED)

    response = owner_client.get(CALENDAR_URL)

    assert response.status_code == 200
    assert job.job_number not in response.content.decode()


def test_technician_calendar_only_lists_their_jobs(
    settings_obj, tech_client, owner, technician, job_creator
):
    settings_obj.daily_job_limit = 10
    settings_obj.save()
    other = Employee.objects.create(full_name="Tech Two", can_be_assigned_jobs=True)
    mine = job_creator(scheduled_start=tomorrow(10), technician=technician)
    theirs = job_creator(scheduled_start=tomorrow(13), technician=other)

    day = timezone.localtime(mine.scheduled_start).date()
    response = tech_client.get(CALENDAR_URL, {"start": day.isoformat()})
    body = response.content.decode()

    assert response.status_code == 200
    assert mine.job_number in body
    assert theirs.job_number not in body
