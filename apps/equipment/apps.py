from __future__ import annotations

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class EquipmentConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.equipment"
    verbose_name = _("Equipment")

    def ready(self) -> None:
        from apps.core import hooks
        from apps.equipment.services import equipment_summary

        hooks.register("equipment_summary", equipment_summary)
