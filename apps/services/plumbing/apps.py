from __future__ import annotations

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class PlumbingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.services.plumbing"
    label = "services_plumbing"
    verbose_name = _("Plumbing module")

    def ready(self) -> None:
        from apps.services.registry import ServiceModuleConfig, register

        from .forms import PlumbingJobInfoForm
        from .models import PlumbingJobInfo

        register(
            ServiceModuleConfig(
                code="plumbing",
                label=_("Plumbing"),
                model=PlumbingJobInfo,
                form=PlumbingJobInfoForm,
                template="services/plumbing/job_detail.html",
                checklist=(
                    _("Water supply isolated"),
                    _("Leak or blockage located"),
                    _("Pipe material verified"),
                    _("Repair completed"),
                    _("Pressure and leak test done"),
                    _("Water flow test done"),
                    _("Site cleaned after work"),
                ),
            )
        )
