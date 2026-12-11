from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import normalize_phone


class Customer(models.Model):
    code = models.CharField(_("customer code"), max_length=20, unique=True, editable=False)
    name = models.CharField(_("name"), max_length=150, db_index=True)
    phone = models.CharField(_("phone"), max_length=20, db_index=True)
    alt_phone = models.CharField(_("alternate phone"), max_length=20, blank=True)
    email = models.EmailField(_("email"), blank=True)
    notes = models.TextField(_("notes"), blank=True)
    is_active = models.BooleanField(_("active"), default=True)
    archived_at = models.DateTimeField(_("archived at"), null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("customer")
        verbose_name_plural = _("customers")
        ordering = ["name"]
        indexes = [models.Index(fields=["is_active", "name"])]

    def __str__(self):
        return f"{self.name} ({self.phone})"

    def save(self, *args, **kwargs):
        self.phone = normalize_phone(self.phone)
        if self.alt_phone:
            self.alt_phone = normalize_phone(self.alt_phone)
        self.name = self.name.strip()
        if self.email:
            self.email = self.email.strip().lower()
        if not self.code:
            from apps.core.services.numbering import next_number

            self.code = next_number("customer", prefix="CUS", width=5)
        super().save(*args, **kwargs)

    def clean(self):
        try:
            self.phone = normalize_phone(self.phone)
        except ValueError as error:
            raise ValidationError({"phone": str(error)}) from error
        if self.alt_phone:
            try:
                self.alt_phone = normalize_phone(self.alt_phone)
            except ValueError as error:
                raise ValidationError({"alt_phone": str(error)}) from error
        if self.email:
            self.email = self.email.strip().lower()
        else:
            self.email = ""

    def archive(self, *, actor=None):
        self.is_active = False
        self.archived_at = timezone.now()
        self.save(update_fields=["is_active", "archived_at", "updated_at"])

    def restore(self):
        self.is_active = True
        self.archived_at = None
        self.save(update_fields=["is_active", "archived_at", "updated_at"])

    @property
    def primary_address(self):
        # Iterate the prefetched relation when the caller prefetched
        # ``addresses`` (list pages); falls back to one query otherwise.
        for address in self.addresses.all():
            if address.is_primary and address.is_active:
                return address
        return None


class CustomerAddress(models.Model):
    customer = models.ForeignKey(
        Customer, verbose_name=_("customer"), on_delete=models.PROTECT, related_name="addresses"
    )
    label = models.CharField(_("label"), max_length=50, blank=True)
    address_line = models.TextField(_("address"))
    area = models.CharField(_("area"), max_length=100)
    city = models.CharField(_("city"), max_length=100, blank=True)
    landmark = models.CharField(_("landmark"), max_length=150, blank=True)
    is_primary = models.BooleanField(_("primary address"), default=False)
    is_active = models.BooleanField(_("active"), default=True)
    notes = models.TextField(_("notes"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("customer address")
        verbose_name_plural = _("customer addresses")
        ordering = ["-is_primary", "label", "id"]
        indexes = [models.Index(fields=["customer", "is_active"])]
        constraints = [
            models.UniqueConstraint(
                fields=["customer"],
                condition=models.Q(is_primary=True),
                name="customeraddress_one_primary",
            )
        ]

    def __str__(self):
        return f"{self.label or self.area} — {self.address_line[:40]}"

    def save(self, *args, **kwargs):
        if self.is_primary:
            with transaction.atomic():
                CustomerAddress.objects.filter(customer=self.customer, is_primary=True).exclude(
                    pk=self.pk
                ).update(is_primary=False)
                super().save(*args, **kwargs)
        else:
            super().save(*args, **kwargs)
        if (
            self.is_active
            and not CustomerAddress.objects.filter(
                customer=self.customer, is_primary=True, is_active=True
            ).exists()
        ):
            CustomerAddress.objects.filter(pk=self.pk).update(is_primary=True)
            self.is_primary = True

    def full_address(self) -> str:
        parts = [self.address_line, self.area, self.city]
        return ", ".join(part for part in parts if part)
