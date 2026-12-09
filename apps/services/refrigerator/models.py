from __future__ import annotations

from django.db import models
from django.utils.translation import gettext_lazy as _

MODULE_CODE = "refrigerator"


class RefrigerationJobInfo(models.Model):
    """1:1 refrigeration extension for a job (DATABASE.md §7.6)."""

    job = models.OneToOneField(
        "jobs.Job",
        verbose_name=_("job"),
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="refrigeration_info",
    )
    appliance_type = models.CharField(_("appliance type"), max_length=50, blank=True)
    brand = models.CharField(_("brand"), max_length=100, blank=True)
    model = models.CharField(_("model"), max_length=100, blank=True)
    gas_type = models.CharField(_("gas type"), max_length=30, blank=True)
    pressure_readings = models.CharField(_("pressure readings"), max_length=100, blank=True)
    leak_test_result = models.CharField(_("leak test result"), max_length=100, blank=True)
    compressor_check = models.CharField(_("compressor check"), max_length=100, blank=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("refrigeration job info")
        verbose_name_plural = _("refrigeration job info")

    def __str__(self) -> str:
        return f"{self.job_id} · {_('Refrigerator')}"

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError

        if self.job_id and self.job.service_module.code != MODULE_CODE:
            raise ValidationError(
                _("Refrigeration details cannot be attached to a %(module)s job.")
                % {"module": self.job.service_module.name}
            )
