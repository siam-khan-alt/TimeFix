"""Reusable equipment register (DATABASE.md §9, BUSINESS_RULES.md §8)."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Equipment(models.Model):
    class Category(models.TextChoices):
        MEASURING = "measuring", _("Measuring")
        POWER_TOOLS = "power_tools", _("Power tools")
        REFRIGERANT = "refrigerant", _("Refrigerant")
        PLUMBING_TOOLS = "plumbing_tools", _("Plumbing tools")
        SAFETY = "safety", _("Safety")
        OTHER = "other", _("Other")

    class Condition(models.TextChoices):
        NEW = "new", _("New")
        GOOD = "good", _("Good")
        FAIR = "fair", _("Fair")
        POOR = "poor", _("Poor")
        OUT_OF_SERVICE = "out_of_service", _("Out of service")

    class Status(models.TextChoices):
        AVAILABLE = "available", _("Available")
        ASSIGNED = "assigned", _("Assigned")
        IN_MAINTENANCE = "in_maintenance", _("In maintenance")
        RETIRED = "retired", _("Retired")

    code = models.CharField(_("equipment code"), max_length=20, unique=True, editable=False)
    name = models.CharField(_("name"), max_length=150)
    category = models.CharField(
        _("category"), max_length=30, choices=Category.choices, default=Category.OTHER
    )
    brand = models.CharField(_("brand"), max_length=100, blank=True)
    model = models.CharField(_("model"), max_length=100, blank=True)
    serial_number = models.CharField(_("serial number"), max_length=100, blank=True)
    purchase_date = models.DateField(_("purchase date"), null=True, blank=True)
    purchase_price = models.DecimalField(
        _("purchase price"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("Informational only; record an expense to affect profit."),
    )
    condition = models.CharField(
        _("condition"), max_length=20, choices=Condition.choices, default=Condition.GOOD
    )
    status = models.CharField(
        _("status"),
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
        db_index=True,
    )
    assigned_employee = models.ForeignKey(
        "core.Employee",
        verbose_name=_("assigned employee"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="equipment",
    )
    notes = models.TextField(_("notes"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("equipment")
        verbose_name_plural = _("equipment")
        ordering = ["name", "code"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["category"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(purchase_price__gte=0) | models.Q(purchase_price__isnull=True),
                name="equipment_purchase_price_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} · {self.name}"

    def save(self, *args, **kwargs):
        if not self.code:
            from apps.core.services.numbering import next_number

            self.code = next_number("equipment", prefix="EQP", width=4)
        super().save(*args, **kwargs)

    @property
    def is_retired(self) -> bool:
        return self.status == self.Status.RETIRED

    @property
    def is_available(self) -> bool:
        return self.status == self.Status.AVAILABLE


class EquipmentMaintenance(models.Model):
    class Type(models.TextChoices):
        SERVICE = "service", _("Service")
        REPAIR = "repair", _("Repair")
        INSPECTION = "inspection", _("Inspection")

    equipment = models.ForeignKey(
        Equipment,
        verbose_name=_("equipment"),
        on_delete=models.CASCADE,
        related_name="maintenance_records",
    )
    maintenance_type = models.CharField(
        _("type"), max_length=20, choices=Type.choices, default=Type.SERVICE
    )
    performed_on = models.DateField(_("performed on"), default=timezone.localdate)
    cost = models.DecimalField(_("cost"), max_digits=12, decimal_places=2, default=0)
    vendor = models.CharField(_("vendor"), max_length=150, blank=True)
    description = models.TextField(_("description"), blank=True)
    next_due_date = models.DateField(_("next due date"), null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("recorded by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("equipment maintenance")
        verbose_name_plural = _("equipment maintenance")
        ordering = ["-performed_on", "-id"]
        indexes = [models.Index(fields=["equipment", "performed_on"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cost__gte=0), name="equipment_maintenance_cost_non_negative"
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.equipment.code} · {self.get_maintenance_type_display()} · {self.performed_on}"
        )
