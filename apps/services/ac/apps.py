from __future__ import annotations

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ACConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.services.ac"
    label = "services_ac"
    verbose_name = _("Air conditioning module")

    def ready(self) -> None:
        from apps.services.registry import ServiceModuleConfig, register

        from .forms import ACJobInfoForm
        from .models import ACJobInfo

        register(
            ServiceModuleConfig(
                code="ac",
                label=_("Air Conditioning"),
                model=ACJobInfo,
                form=ACJobInfoForm,
                template="services/ac/job_detail.html",
                checklist=(
                    _("Unit type and tonnage confirmed"),
                    _("Power supply and electrical check done"),
                    _("Filter and coil cleaning done"),
                    _("Drain line checked"),
                    _("Pressure reading recorded"),
                    _("Leak test completed"),
                    _("Cooling test completed"),
                    _("Bracket, level and vacuum steps recorded"),
                ),
            )
        )
