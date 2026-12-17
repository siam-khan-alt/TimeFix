from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import ServiceCatalogItem, ServiceModule
from apps.core.models import Employee
from apps.customers.models import Customer, CustomerAddress
from apps.jobs.storage import private_storage


class Job(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", _("Requested")
        CONFIRMED = "confirmed", _("Confirmed")
        EN_ROUTE = "en_route", _("En route")
        ARRIVED = "arrived", _("Arrived")
        IN_PROGRESS = "in_progress", _("In progress")
        COMPLETED = "completed", _("Completed")
        CANCELLED = "cancelled", _("Cancelled")
        NO_SHOW = "no_show", _("No show")

    class Source(models.TextChoices):
        PHONE = "phone", _("Phone")
        WALK_IN = "walk_in", _("Walk in")
        REFERRAL = "referral", _("Referral")
        RETURNING = "returning", _("Returning customer")
        OTHER = "other", _("Other")

    class Priority(models.TextChoices):
        NORMAL = "normal", _("Normal")
        URGENT = "urgent", _("Urgent")

    OPEN_STATUSES = [
        "requested",
        "confirmed",
        "en_route",
        "arrived",
        "in_progress",
    ]
    CAPACITY_STATUSES = [
        "requested",
        "confirmed",
        "en_route",
        "arrived",
        "in_progress",
        "completed",
    ]
    TERMINAL_STATUSES = ["completed", "cancelled", "no_show"]

    job_number = models.CharField(_("job number"), max_length=24, unique=True, editable=False)
    customer = models.ForeignKey(
        Customer, verbose_name=_("customer"), on_delete=models.PROTECT, related_name="jobs"
    )
    service_address = models.ForeignKey(
        CustomerAddress,
        verbose_name=_("service address"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="jobs",
    )
    address_snapshot = models.TextField(_("address snapshot"))
    service_module = models.ForeignKey(
        ServiceModule,
        verbose_name=_("service module"),
        on_delete=models.PROTECT,
        related_name="jobs",
    )
    catalog_item = models.ForeignKey(
        ServiceCatalogItem,
        verbose_name=_("catalog item"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="jobs",
    )
    maintenance_plan = models.ForeignKey(
        "maintenance.MaintenancePlan",
        verbose_name=_("maintenance plan"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="jobs",
    )
    problem_description = models.TextField(_("problem description"))
    source = models.CharField(
        _("source"), max_length=20, choices=Source.choices, default=Source.PHONE
    )
    priority = models.CharField(
        _("priority"), max_length=10, choices=Priority.choices, default=Priority.NORMAL
    )
    status = models.CharField(
        _("status"), max_length=20, choices=Status.choices, default=Status.REQUESTED, db_index=True
    )
    scheduled_start = models.DateTimeField(
        _("scheduled start"), null=True, blank=True, db_index=True
    )
    estimated_duration_minutes = models.PositiveSmallIntegerField(
        _("estimated duration (minutes)"), default=120
    )
    assigned_technician = models.ForeignKey(
        Employee,
        verbose_name=_("assigned technician"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="jobs",
    )
    is_warranty = models.BooleanField(_("warranty visit"), default=False)
    warranty_of_job = models.ForeignKey(
        "self",
        verbose_name=_("warranty of job"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="warranty_jobs",
    )
    labor_charge = models.DecimalField(
        _("labor charge"), max_digits=12, decimal_places=2, default=0
    )
    other_charge = models.DecimalField(
        _("other charge"), max_digits=12, decimal_places=2, default=0
    )
    discount_amount = models.DecimalField(
        _("discount amount"), max_digits=12, decimal_places=2, default=0
    )
    diagnosis = models.TextField(_("diagnosis"), blank=True)
    work_performed = models.TextField(_("work performed"), blank=True)
    internal_notes = models.TextField(_("internal notes"), blank=True)
    customer_visible_notes = models.TextField(_("customer visible notes"), blank=True)
    arrival_at = models.DateTimeField(_("arrival at"), null=True, blank=True)
    started_at = models.DateTimeField(_("started at"), null=True, blank=True)
    completed_at = models.DateTimeField(_("completed at"), null=True, blank=True)
    cancelled_at = models.DateTimeField(_("cancelled at"), null=True, blank=True)
    no_show_at = models.DateTimeField(_("no show at"), null=True, blank=True)
    cancellation_reason = models.TextField(_("cancellation reason"), blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("cancelled by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cancelled_jobs",
    )
    delay_reason = models.TextField(_("delay reason"), blank=True)
    reschedule_count = models.PositiveSmallIntegerField(_("reschedule count"), default=0)
    last_reschedule_reason = models.TextField(_("last reschedule reason"), blank=True)
    schedule_override = models.BooleanField(_("schedule override"), default=False)
    schedule_override_reason = models.TextField(_("schedule override reason"), blank=True)
    warranty_days = models.PositiveSmallIntegerField(_("warranty days"), null=True, blank=True)
    warranty_ends_on = models.DateField(_("warranty ends on"), null=True, blank=True)
    follow_up_date = models.DateField(_("follow-up date"), null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_jobs",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("job")
        verbose_name_plural = _("jobs")
        ordering = ["-scheduled_start", "-created_at"]
        indexes = [
            models.Index(fields=["status", "scheduled_start"]),
            models.Index(fields=["assigned_technician", "scheduled_start"]),
            models.Index(fields=["customer", "created_at"]),
            models.Index(fields=["service_module", "completed_at"]),
            models.Index(fields=["status", "completed_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(estimated_duration_minutes__gte=15)
                & models.Q(estimated_duration_minutes__lte=480),
                name="job_duration_range",
            ),
            models.CheckConstraint(
                condition=models.Q(labor_charge__gte=0)
                & models.Q(other_charge__gte=0)
                & models.Q(discount_amount__gte=0),
                name="job_charges_non_negative",
            ),
        ]

    def __str__(self):
        return self.job_number

    def save(self, *args, **kwargs):
        if not self.job_number:
            from apps.core.services.numbering import next_number

            self.job_number = next_number(
                "job", prefix="JOB", width=4, annual=True, on_date=timezone.localdate()
            )
        super().save(*args, **kwargs)

    @property
    def scheduled_end(self):
        if not self.scheduled_start:
            return None
        return self.scheduled_start + timedelta(minutes=self.estimated_duration_minutes)

    def is_terminal(self) -> bool:
        return self.status in self.TERMINAL_STATUSES


class JobHistory(models.Model):
    class EventType(models.TextChoices):
        CREATED = "created", _("Created")
        STATUS_CHANGE = "status_change", _("Status change")
        RESCHEDULED = "rescheduled", _("Rescheduled")
        ASSIGNMENT_CHANGED = "assignment_changed", _("Assignment changed")
        SCHEDULE_OVERRIDE = "schedule_override", _("Schedule override")
        COMPLETION_CORRECTED = "completion_corrected", _("Completion corrected")

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="history")
    event_type = models.CharField(_("event type"), max_length=30, choices=EventType.choices)
    from_status = models.CharField(_("from status"), max_length=20, blank=True)
    to_status = models.CharField(_("to status"), max_length=20, blank=True)
    details = models.JSONField(_("details"), null=True, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("changed by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    reason = models.TextField(_("reason"), blank=True)
    notes = models.TextField(_("notes"), blank=True)
    changed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("job history")
        verbose_name_plural = _("job history")
        ordering = ["changed_at", "id"]
        indexes = [models.Index(fields=["job", "changed_at"])]

    def __str__(self):
        return f"{self.job.job_number}: {self.event_type}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Job history entries are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Job history entries cannot be deleted.")


class JobTask(models.Model):
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="tasks")
    label = models.CharField(_("label"), max_length=200)
    is_done = models.BooleanField(_("done"), default=False)
    done_at = models.DateTimeField(_("done at"), null=True, blank=True)
    notes = models.TextField(_("notes"), blank=True)
    sort_order = models.PositiveSmallIntegerField(_("sort order"), default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("job task")
        verbose_name_plural = _("job tasks")
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.label


class JobPart(models.Model):
    class Purchaser(models.TextChoices):
        CUSTOMER = "customer", _("Customer purchased")
        BUSINESS = "business", _("Business purchased")

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="parts")
    part_name = models.CharField(_("part name"), max_length=150)
    brand = models.CharField(_("brand"), max_length=100, blank=True)
    model_spec = models.CharField(_("model / specification"), max_length=150, blank=True)
    quantity = models.DecimalField(_("quantity"), max_digits=10, decimal_places=2, default=1)
    unit = models.CharField(_("unit"), max_length=20, blank=True)
    purchaser = models.CharField(_("purchaser"), max_length=10, choices=Purchaser.choices)
    estimated_unit_price = models.DecimalField(
        _("estimated unit price"), max_digits=12, decimal_places=2, null=True, blank=True
    )
    actual_unit_price = models.DecimalField(
        _("actual unit price"), max_digits=12, decimal_places=2, null=True, blank=True
    )
    customer_unit_price = models.DecimalField(
        _("customer unit price"), max_digits=12, decimal_places=2, null=True, blank=True
    )
    purchased_on = models.DateField(_("purchased on"), null=True, blank=True)
    notes = models.TextField(_("notes"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("job part")
        verbose_name_plural = _("job parts")
        ordering = ["id"]
        indexes = [
            models.Index(fields=["job"]),
            models.Index(fields=["purchaser"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name="jobpart_quantity_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(estimated_unit_price__gte=0)
                | models.Q(estimated_unit_price__isnull=True),
                name="jobpart_estimated_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(actual_unit_price__gte=0)
                | models.Q(actual_unit_price__isnull=True),
                name="jobpart_actual_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(customer_unit_price__gte=0)
                | models.Q(customer_unit_price__isnull=True),
                name="jobpart_customer_price_non_negative",
            ),
        ]

    def __str__(self):
        return self.part_name

    def save(self, *args, **kwargs):
        # Customer-purchased parts never carry financial values (BR-303).
        if self.purchaser == self.Purchaser.CUSTOMER:
            self.actual_unit_price = None
            self.customer_unit_price = None
        super().save(*args, **kwargs)


def attachment_upload_to(instance, filename):
    suffix = Path(filename).suffix.lower()
    return f"jobs/{instance.job_id}/{uuid.uuid4().hex}{suffix}"


class JobAttachment(models.Model):
    class Kind(models.TextChoices):
        PHOTO_BEFORE = "photo_before", _("Before photo")
        PHOTO_AFTER = "photo_after", _("After photo")
        RECEIPT = "receipt", _("Receipt")
        OTHER = "other", _("Other")

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(
        _("file"),
        upload_to=attachment_upload_to,
        storage=private_storage,
    )
    original_filename = models.CharField(_("original filename"), max_length=255, blank=True)
    kind = models.CharField(_("kind"), max_length=20, choices=Kind.choices)
    notes = models.CharField(_("notes"), max_length=255, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("uploaded by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="uploaded_job_attachments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("job attachment")
        verbose_name_plural = _("job attachments")
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["job", "created_at"])]

    def __str__(self):
        return f"{self.job.job_number}: {self.kind}"
