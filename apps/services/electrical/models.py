from __future__ import annotations

from django.db import models
from django.utils.translation import gettext_lazy as _

MODULE_CODE = "electrical"


class ElectricalJobInfo(models.Model):
    """1:1 electrical extension for a job (DATABASE.md §7.6)."""

    job = models.OneToOneField(
        "jobs.Job",
        verbose_name=_("job"),
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="electrical_info",
    )
    wiring_type = models.CharField(_("wiring type"), max_length=50, blank=True)
    circuit_points = models.PositiveSmallIntegerField(_("circuit points"), null=True, blank=True)
    voltage_reading = models.CharField(_("voltage reading"), max_length=50, blank=True)
    insulation_test_result = models.CharField(
        _("insulation test result"), max_length=100, blank=True
    )
    safety_checks_done = models.BooleanField(_("safety checks done"), default=False)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("electrical job info")
        verbose_name_plural = _("electrical job info")

    def __str__(self) -> str:
        return f"{self.job_id} · {_('Electrical')}"

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError

        if self.job_id and self.job.service_module.code != MODULE_CODE:
            raise ValidationError(
                _("Electrical details cannot be attached to a %(module)s job.")
                % {"module": self.job.service_module.name}
            )
