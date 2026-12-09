from __future__ import annotations

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ElectricalConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.services.electrical"
    label = "services_electrical"
    verbose_name = _("Electrical module")

    def ready(self) -> None:
        from apps.services.registry import ServiceModuleConfig, register

        from .forms import ElectricalJobInfoForm
        from .models import ElectricalJobInfo

        register(
            ServiceModuleConfig(
                code="electrical",
                label=_("Electrical"),
                model=ElectricalJobInfo,
                form=ElectricalJobInfoForm,
                template="services/electrical/job_detail.html",
                checklist=(
                    _("Power isolated before work"),
                    _("Supply voltage verified"),
                    _("Earthing checked"),
                    _("Breaker rating appropriate"),
                    _("Test run with the customer present"),
                    _("Site cleaned after work"),
                ),
            )
        )
