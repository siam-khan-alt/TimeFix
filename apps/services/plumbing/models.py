from __future__ import annotations

from django.db import models
from django.utils.translation import gettext_lazy as _

MODULE_CODE = "plumbing"


class PlumbingJobInfo(models.Model):
    """1:1 plumbing extension for a job (DATABASE.md §7.6)."""

    job = models.OneToOneField(
        "jobs.Job",
        verbose_name=_("job"),
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="plumbing_info",
    )
    issue_type = models.CharField(_("issue type"), max_length=50, blank=True)
    pipe_material = models.CharField(_("pipe material"), max_length=50, blank=True)
    leak_location = models.CharField(_("leak location"), max_length=150, blank=True)
    water_pressure = models.CharField(_("water pressure"), max_length=50, blank=True)
    pressure_test_result = models.CharField(_("pressure test result"), max_length=100, blank=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("plumbing job info")
        verbose_name_plural = _("plumbing job info")

    def __str__(self) -> str:
        return f"{self.job_id} · {_('Plumbing')}"

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError

        if self.job_id and self.job.service_module.code != MODULE_CODE:
            raise ValidationError(
                _("Plumbing details cannot be attached to a %(module)s job.")
                % {"module": self.job.service_module.name}
            )
