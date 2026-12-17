from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class MaintenanceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.maintenance"
    verbose_name = _("Maintenance plans")

    def ready(self) -> None:
        from apps.core import hooks
        from apps.maintenance.services import (
            link_maintenance_plan_to_job,
            maintenance_plan_prefill,
        )

        hooks.register("maintenance_plan_prefill", maintenance_plan_prefill)
        hooks.register("maintenance_job_created", link_maintenance_plan_to_job)
