from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.finance.money import money


class Quotation(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        SENT = "sent", _("Sent")
        ACCEPTED = "accepted", _("Accepted")
        REJECTED = "rejected", _("Rejected")
        EXPIRED = "expired", _("Expired")

    number = models.CharField(_("number"), max_length=24, unique=True, editable=False)
    customer = models.ForeignKey(
        "customers.Customer",
        verbose_name=_("customer"),
        on_delete=models.PROTECT,
        related_name="quotations",
    )
    job = models.ForeignKey(
        "jobs.Job",
        verbose_name=_("job"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="quotations",
    )
    status = models.CharField(
        _("status"), max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    issue_date = models.DateField(_("issue date"), default=timezone.localdate)
    valid_until = models.DateField(_("valid until"), null=True, blank=True)
    subtotal = models.DecimalField(_("subtotal"), max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(_("discount"), max_digits=12, decimal_places=2, default=0)
    total_amount = models.DecimalField(_("total"), max_digits=12, decimal_places=2, default=0)
    notes = models.TextField(_("notes"), blank=True)
    terms = models.TextField(_("terms"), blank=True)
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
        verbose_name = _("quotation")
        verbose_name_plural = _("quotations")
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["status", "issue_date"]),
            models.Index(fields=["customer", "status"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(subtotal__gte=0), name="quotation_subtotal_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0),
                name="quotation_discount_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gte=0), name="quotation_total_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__lte=F("subtotal")),
                name="quotation_discount_within_subtotal",
            ),
        ]

    def __str__(self) -> str:
        return self.number

    def save(self, *args, **kwargs):
        if not self.number:
            from apps.core.services.numbering import next_number

            self.number = next_number(
                "quotation",
                prefix="QTN",
                width=4,
                annual=True,
                on_date=self.issue_date or timezone.localdate(),
            )
        super().save(*args, **kwargs)

    def is_editable(self) -> bool:
        return self.status == self.Status.DRAFT

    def is_expired(self) -> bool:
        return bool(
            self.valid_until
            and self.status in {self.Status.DRAFT, self.Status.SENT}
            and self.valid_until < timezone.localdate()
        )


class QuotationLine(models.Model):
    quotation = models.ForeignKey(
        Quotation,
        verbose_name=_("quotation"),
        on_delete=models.CASCADE,
        related_name="lines",
    )
    description = models.CharField(_("description"), max_length=255)
    quantity = models.DecimalField(_("quantity"), max_digits=10, decimal_places=2)
    unit_price = models.DecimalField(_("unit price"), max_digits=12, decimal_places=2)
    line_total = models.DecimalField(_("line total"), max_digits=12, decimal_places=2, default=0)
    sort_order = models.PositiveSmallIntegerField(_("sort order"), default=0)

    class Meta:
        verbose_name = _("quotation line")
        verbose_name_plural = _("quotation lines")
        ordering = ["sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="quotationline_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0), name="quotationline_price_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(line_total__gte=0), name="quotationline_total_non_negative"
            ),
        ]

    def __str__(self) -> str:
        return self.description

    def save(self, *args, **kwargs):
        self.line_total = money(self.quantity * self.unit_price)
        super().save(*args, **kwargs)
