from __future__ import annotations

from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

MODULE_CODE = "ac"


class ACJobInfo(models.Model):
    """1:1 air-conditioning extension for a job (DATABASE.md §7.6)."""

    job = models.OneToOneField(
        "jobs.Job",
        verbose_name=_("job"),
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="ac_info",
    )
    unit_type = models.CharField(_("unit type"), max_length=50, blank=True)
    tonnage = models.DecimalField(
        _("tonnage"),
        max_digits=4,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    gas_type = models.CharField(_("gas type"), max_length=30, blank=True)
    service_kind = models.CharField(_("service kind"), max_length=50, blank=True)
    pressure_readings = models.CharField(_("pressure readings"), max_length=100, blank=True)
    cleaning_done = models.BooleanField(_("cleaning done"), default=False)
    electrical_check = models.CharField(_("electrical check"), max_length=100, blank=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("AC job info")
        verbose_name_plural = _("AC job info")

    def __str__(self) -> str:
        return f"{self.job_id} · {_('Air Conditioning')}"

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError

        if self.job_id and self.job.service_module.code != MODULE_CODE:
            raise ValidationError(
                _("Air conditioning details cannot be attached to a %(module)s job.")
                % {"module": self.job.service_module.name}
            )
