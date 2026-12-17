from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.core.models import AuditLog, Employee
from apps.jobs.models import JobAttachment
from apps.jobs.services.attachments import add_attachment
from apps.jobs.services.exceptions import WorkflowError

from .conftest import tomorrow

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
JPG = b"\xff\xd8\xff\xe0" + b"0" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"0" * 32
PDF = b"%PDF-1.4\n" + b"0" * 32


def _png(name="photo.png", content=PNG, content_type="image/png"):
    return SimpleUploadedFile(name, content, content_type=content_type)


def test_owner_uploads_private_photo_and_audit_is_recorded(
    owner_client, owner, job_creator, settings
):
    job = job_creator(scheduled_start=tomorrow(10))
    response = owner_client.post(
        reverse("jobs:attachment_add", args=[job.pk]),
        {"kind": JobAttachment.Kind.PHOTO_BEFORE, "file": _png(), "notes": "Before work"},
    )

    assert response.status_code == 302
    attachment = JobAttachment.objects.get()
    assert attachment.job == job
    assert attachment.kind == JobAttachment.Kind.PHOTO_BEFORE
    assert attachment.original_filename == "photo.png"
    assert attachment.uploaded_by == owner
    assert attachment.notes == "Before work"
    assert attachment.file.name.startswith(f"jobs/{job.pk}/")
    assert "photo" not in attachment.file.name.rsplit("/", 1)[-1]
    stored_path = settings.PRIVATE_MEDIA_ROOT / attachment.file.name
    assert stored_path.exists()
    assert not str(stored_path).startswith(str(settings.MEDIA_ROOT))
    assert AuditLog.objects.filter(
        action=AuditLog.Action.CREATE,
        entity_type="jobs.JobAttachment",
        entity_id=str(attachment.pk),
    ).exists()


@pytest.mark.parametrize(
    "kind,file",
    [
        (JobAttachment.Kind.PHOTO_AFTER, _png()),
        (
            JobAttachment.Kind.RECEIPT,
            SimpleUploadedFile("receipt.pdf", PDF, content_type="application/pdf"),
        ),
        (
            JobAttachment.Kind.OTHER,
            SimpleUploadedFile("after.webp", WEBP, content_type="image/webp"),
        ),
        (
            JobAttachment.Kind.PHOTO_AFTER,
            SimpleUploadedFile("after.jpg", JPG, content_type="image/jpeg"),
        ),
    ],
)
def test_supported_attachment_types_are_accepted(owner, job_creator, kind, file):
    job = job_creator(scheduled_start=None)
    attachment = add_attachment(job, uploaded_file=file, kind=kind, actor=owner)
    assert attachment.pk is not None


def test_rejects_spoofed_extension_mime_and_pdf_photo(owner_client, job_creator):
    job = job_creator(scheduled_start=None)
    url = reverse("jobs:attachment_add", args=[job.pk])
    bad_files = [
        SimpleUploadedFile("fake.png", b"<html>bad</html>", content_type="image/png"),
        SimpleUploadedFile("fake.png", PNG, content_type="text/html"),
        SimpleUploadedFile("fake.jpg", PNG, content_type="image/jpeg"),
        SimpleUploadedFile("receipt.pdf", PDF, content_type="image/png"),
    ]
    for bad in bad_files:
        response = owner_client.post(
            url,
            {"kind": JobAttachment.Kind.PHOTO_BEFORE, "file": bad},
        )
        assert response.status_code == 200
        assert JobAttachment.objects.count() == 0

    response = owner_client.post(
        url,
        {
            "kind": JobAttachment.Kind.PHOTO_BEFORE,
            "file": SimpleUploadedFile("receipt.pdf", PDF, content_type="application/pdf"),
        },
    )
    assert response.status_code == 200
    assert "PDF files can only be attached as receipts." in response.content.decode()
    assert JobAttachment.objects.count() == 0


def test_rejects_oversized_image_and_pdf_receipts(owner, job_creator):
    job = job_creator(scheduled_start=None)
    huge_image = SimpleUploadedFile(
        "huge.png",
        b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024),
        content_type="image/png",
    )
    with pytest.raises(WorkflowError):
        add_attachment(job, uploaded_file=huge_image, kind=JobAttachment.Kind.PHOTO_AFTER)

    huge_pdf = SimpleUploadedFile(
        "huge.pdf",
        b"%PDF-1.4\n" + b"0" * (10 * 1024 * 1024),
        content_type="application/pdf",
    )
    with pytest.raises(WorkflowError):
        add_attachment(job, uploaded_file=huge_pdf, kind=JobAttachment.Kind.RECEIPT)


def test_per_job_attachment_cap(owner, owner_client, job_creator):
    job = job_creator(scheduled_start=None)
    for index in range(10):
        add_attachment(
            job,
            uploaded_file=_png(f"photo-{index}.png"),
            kind=JobAttachment.Kind.OTHER,
            actor=owner,
        )
    assert JobAttachment.objects.count() == 10

    response = owner_client.post(
        reverse("jobs:attachment_add", args=[job.pk]),
        {"kind": JobAttachment.Kind.OTHER, "file": _png("eleventh.png")},
    )
    assert response.status_code == 200
    assert "at most 10 attachments" in response.content.decode()
    assert JobAttachment.objects.count() == 10


def test_technician_can_access_only_assigned_job_attachments(
    owner, owner_client, technician, tech_client, job_creator
):
    other = Employee.objects.create(full_name="Tech Two", can_be_assigned_jobs=True)
    mine = job_creator(scheduled_start=tomorrow(10), technician=technician)
    theirs = job_creator(scheduled_start=tomorrow(13), technician=other)
    mine_attachment = add_attachment(
        mine,
        uploaded_file=_png("mine.png"),
        kind=JobAttachment.Kind.PHOTO_AFTER,
        actor=owner,
    )
    theirs_attachment = add_attachment(
        theirs,
        uploaded_file=_png("theirs.png"),
        kind=JobAttachment.Kind.PHOTO_AFTER,
        actor=owner,
    )

    own_url = reverse("jobs:attachment_download", args=[mine.pk, mine_attachment.pk])
    assert tech_client.get(own_url).status_code == 200
    assert (
        tech_client.post(
            reverse("jobs:attachment_add", args=[mine.pk]),
            {"kind": JobAttachment.Kind.OTHER, "file": _png("tech.png")},
        ).status_code
        == 302
    )
    assert JobAttachment.objects.filter(job=mine).count() == 2

    other_url = reverse("jobs:attachment_download", args=[theirs.pk, theirs_attachment.pk])
    assert tech_client.get(other_url).status_code == 404
    assert (
        tech_client.post(
            reverse("jobs:attachment_add", args=[theirs.pk]),
            {"kind": JobAttachment.Kind.OTHER, "file": _png("blocked.png")},
        ).status_code
        == 404
    )
    assert JobAttachment.objects.filter(job=theirs).count() == 1


def test_attachment_download_headers_and_job_detail_listing(owner_client, owner, job_creator):
    job = job_creator(scheduled_start=None)
    photo = add_attachment(
        job, uploaded_file=_png("site.png"), kind=JobAttachment.Kind.PHOTO_BEFORE, actor=owner
    )
    receipt = add_attachment(
        job,
        uploaded_file=SimpleUploadedFile("bill.pdf", PDF, content_type="application/pdf"),
        kind=JobAttachment.Kind.RECEIPT,
        actor=owner,
    )

    detail = owner_client.get(reverse("jobs:detail", args=[job.pk]))
    body = detail.content.decode()
    assert "site.png" in body
    assert "bill.pdf" in body
    assert reverse("jobs:attachment_download", args=[job.pk, photo.pk]) in body

    photo_response = owner_client.get(reverse("jobs:attachment_download", args=[job.pk, photo.pk]))
    assert photo_response.status_code == 200
    assert photo_response["Content-Type"] == "image/png"
    assert photo_response["X-Content-Type-Options"] == "nosniff"
    assert "attachment;" not in photo_response["Content-Disposition"]
    assert b"".join(photo_response.streaming_content) == PNG

    pdf_response = owner_client.get(reverse("jobs:attachment_download", args=[job.pk, receipt.pk]))
    assert pdf_response.status_code == 200
    assert pdf_response["Content-Type"] == "application/pdf"
    assert pdf_response["X-Content-Type-Options"] == "nosniff"
    assert pdf_response["Content-Disposition"].startswith("attachment;")
    assert b"".join(pdf_response.streaming_content) == PDF


def test_anonymous_user_is_redirected_from_attachment_endpoints(client, owner, job_creator):
    job = job_creator(scheduled_start=None)
    attachment = add_attachment(
        job, uploaded_file=_png(), kind=JobAttachment.Kind.OTHER, actor=owner
    )
    download = client.get(reverse("jobs:attachment_download", args=[job.pk, attachment.pk]))
    assert download.status_code == 302
    assert reverse("login") in download["Location"]
    upload = client.post(
        reverse("jobs:attachment_add", args=[job.pk]),
        {"kind": JobAttachment.Kind.OTHER, "file": _png()},
    )
    assert upload.status_code == 302
