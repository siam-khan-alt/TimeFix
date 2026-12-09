from __future__ import annotations

from django.db import models
from django.utils.translation import gettext_lazy as _


class ServiceModule(models.Model):
    code = models.CharField(_("code"), max_length=20, unique=True)
    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(_("description"), blank=True)
    is_enabled = models.BooleanField(_("enabled"), default=True)
    sort_order = models.PositiveSmallIntegerField(_("sort order"), default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("service module")
        verbose_name_plural = _("service modules")
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.name


class ServiceCatalogItem(models.Model):
    module = models.ForeignKey(
        ServiceModule,
        verbose_name=_("module"),
        on_delete=models.PROTECT,
        related_name="catalog_items",
    )
    name = models.CharField(_("name"), max_length=150)
    description = models.TextField(_("description"), blank=True)
    default_duration_minutes = models.PositiveSmallIntegerField(
        _("default duration (minutes)"), default=120
    )
    default_labor_charge = models.DecimalField(
        _("default labor charge"), max_digits=12, decimal_places=2, default=0
    )
    default_warranty_days = models.PositiveSmallIntegerField(
        _("default warranty days"), null=True, blank=True
    )
    is_active = models.BooleanField(_("active"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("catalog item")
        verbose_name_plural = _("catalog items")
        ordering = ["module__sort_order", "name"]
        indexes = [models.Index(fields=["module", "is_active"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(default_duration_minutes__gte=1)
                & models.Q(default_duration_minutes__lte=480),
                name="catalogitem_duration_range",
            ),
            models.CheckConstraint(
                condition=models.Q(default_labor_charge__gte=0),
                name="catalogitem_labor_non_negative",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.module.name})"
