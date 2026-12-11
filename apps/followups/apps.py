from __future__ import annotations

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class FollowupsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.followups"
    verbose_name = _("Follow-ups")

    def ready(self) -> None:
        from apps.core import hooks
        from apps.followups.services import (
            customer_contact_log,
            customer_open_complaints,
            customer_open_follow_ups,
            dashboard_attention,
            job_feedback,
            job_followup_suggestion,
        )

        hooks.register("dashboard_attention", dashboard_attention)
        hooks.register("job_followup_suggestion", job_followup_suggestion)
        hooks.register("job_feedback", job_feedback)
        hooks.register("customer_contact_log", customer_contact_log)
        hooks.register("customer_open_follow_ups", customer_open_follow_ups)
        hooks.register("customer_open_complaints", customer_open_complaints)
