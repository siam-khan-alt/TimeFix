"""Customer preventive-maintenance plans (AMC register, register only)."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class MaintenancePlan(models.Model):
    customer = models.ForeignKey(
        "customers.Customer",
        verbose_name=_("customer"),
        on_delete=models.PROTECT,
        related_name="maintenance_plans",
    )
    title = models.CharField(_("plan name"), max_length=150)
    start_date = models.DateField(_("start date"))
    end_date = models.DateField(_("end date"))
    visit_interval_days = models.PositiveSmallIntegerField(_("visit interval (days)"), default=90)
    next_visit_date = models.DateField(_("next visit date"), null=True, blank=True)
    notes = models.TextField(_("notes"), blank=True)
    is_active = models.BooleanField(_("active"), default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("maintenance plan")
        verbose_name_plural = _("maintenance plans")
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["customer", "end_date"]),
            models.Index(fields=["is_active", "next_visit_date"]),
            models.Index(fields=["is_active", "end_date"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(visit_interval_days__gte=1)
                & models.Q(visit_interval_days__lte=365),
                name="maintenance_plan_interval_range",
            ),
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F("start_date")),
                name="maintenance_plan_dates_order",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} · {self.customer.name}"

    @property
    def is_expired(self) -> bool:
        return self.end_date < timezone.localdate()

    @property
    def visit_overdue(self) -> bool:
        today = timezone.localdate()
        return bool(
            self.is_active
            and not self.is_expired
            and self.next_visit_date
            and self.next_visit_date < today
        )

    @property
    def visit_due_soon(self) -> bool:
        today = timezone.localdate()
        return bool(
            self.is_active
            and not self.is_expired
            and self.next_visit_date
            and today <= self.next_visit_date <= today + timedelta(days=30)
        )

    @property
    def renewal_due_soon(self) -> bool:
        today = timezone.localdate()
        return bool(
            self.is_active
            and not self.is_expired
            and today <= self.end_date <= today + timedelta(days=30)
        )
