from __future__ import annotations

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class RefrigeratorConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.services.refrigerator"
    label = "services_refrigerator"
    verbose_name = _("Refrigerator module")

    def ready(self) -> None:
        from apps.services.registry import ServiceModuleConfig, register

        from .forms import RefrigerationJobInfoForm
        from .models import RefrigerationJobInfo

        register(
            ServiceModuleConfig(
                code="refrigerator",
                label=_("Refrigerator"),
                model=RefrigerationJobInfo,
                form=RefrigerationJobInfoForm,
                template="services/refrigerator/job_detail.html",
                checklist=(
                    _("Cooling complaint and model confirmed"),
                    _("Door seals and condenser inspected"),
                    _("Pressure test completed"),
                    _("Leak test done before and after charging"),
                    _("Cooling verified"),
                    _("Gas type recorded"),
                    _("Demonstrated the result to the customer"),
                ),
            )
        )
