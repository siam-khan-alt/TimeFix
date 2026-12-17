"""Private job attachment upload validation and storage (SECURITY.md §6)."""

from __future__ import annotations

import re
from pathlib import Path

from django.db import transaction
from django.utils.translation import gettext_lazy as _

from apps.core.models import AuditLog
from apps.core.services.audit import record_audit, snapshot
from apps.jobs.models import Job, JobAttachment
from apps.jobs.services.exceptions import WorkflowError

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS_PER_JOB = 10

EXTENSION_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}
TYPE_EXTENSIONS = {
    "image/jpeg": {".jpg", ".jpeg"},
    "image/png": {".png"},
    "image/webp": {".webp"},
    "application/pdf": {".pdf"},
}
TYPE_MIMES = {
    "image/jpeg": {"image/jpeg", "image/jpg", "image/pjpeg"},
    "image/png": {"image/png"},
    "image/webp": {"image/webp"},
    "application/pdf": {"application/pdf", "application/x-pdf"},
}
MAX_BYTES = {
    "image/jpeg": MAX_IMAGE_BYTES,
    "image/png": MAX_IMAGE_BYTES,
    "image/webp": MAX_IMAGE_BYTES,
    "application/pdf": MAX_PDF_BYTES,
}
SAFE_FILENAME = re.compile(r"[\x00-\x1f\x7f/\\]+")


def clean_original_filename(name: str) -> str:
    base = Path(name or "").name.strip()
    base = SAFE_FILENAME.sub("_", base)
    return (base or "file")[:255]


def _sniff_type(uploaded_file) -> str | None:
    uploaded_file.seek(0)
    head = uploaded_file.read(16)
    uploaded_file.seek(0)
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def validate_attachment_file(uploaded_file, kind: str) -> dict:
    """Validate extension, declared MIME, magic bytes, kind and size."""
    if kind not in JobAttachment.Kind.values:
        raise WorkflowError(_("Choose an attachment type."))
    if uploaded_file is None:
        raise WorkflowError(_("Choose a file to upload."))
    filename = clean_original_filename(uploaded_file.name)
    extension = Path(filename).suffix.lower()
    detected = _sniff_type(uploaded_file)
    if detected is None:
        raise WorkflowError(_("Only JPEG, PNG, WebP or PDF files can be attached."))
    if extension not in EXTENSION_TYPES or EXTENSION_TYPES[extension] != detected:
        raise WorkflowError(_("The file extension does not match the file contents."))
    if extension not in TYPE_EXTENSIONS[detected]:
        raise WorkflowError(_("The file extension does not match the file contents."))
    declared = (getattr(uploaded_file, "content_type", "") or "").split(";")[0].strip().lower()
    if declared not in TYPE_MIMES[detected]:
        raise WorkflowError(_("The file type does not match the file contents."))
    if detected == "application/pdf" and kind != JobAttachment.Kind.RECEIPT:
        raise WorkflowError(_("PDF files can only be attached as receipts."))
    size = getattr(uploaded_file, "size", 0) or 0
    if size <= 0:
        raise WorkflowError(_("The uploaded file is empty."))
    if size > MAX_BYTES[detected]:
        if detected == "application/pdf":
            raise WorkflowError(_("PDF receipts must be 10 MB or smaller."))
        raise WorkflowError(_("Images must be 5 MB or smaller."))
    return {
        "filename": filename,
        "extension": extension,
        "content_type": detected,
        "size": size,
    }


@transaction.atomic
def add_attachment(
    job: Job,
    *,
    uploaded_file,
    kind: str,
    notes: str = "",
    actor=None,
    request=None,
) -> JobAttachment:
    """Store a private attachment for a job and record an audit entry."""
    lock_job = Job.objects.select_for_update().get(pk=job.pk)
    info = validate_attachment_file(uploaded_file, kind)
    if lock_job.attachments.count() >= MAX_ATTACHMENTS_PER_JOB:
        raise WorkflowError(_("A job can have at most 10 attachments."))
    attachment = JobAttachment(
        job=lock_job,
        kind=kind,
        notes=(notes or "").strip()[:255],
        original_filename=info["filename"],
        uploaded_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    try:
        attachment.file.save(info["filename"], uploaded_file, save=False)
        attachment.save()
    except Exception:
        if attachment.file and attachment.file.name:
            attachment.file.delete(save=False)
        raise
    uploaded_file.seek(0)
    record_audit(
        action=AuditLog.Action.CREATE,
        entity_type="jobs.JobAttachment",
        entity_id=attachment.pk,
        actor=actor,
        after=snapshot(attachment, ["job_id", "kind", "original_filename", "notes"]),
        request=request,
    )
    return attachment
