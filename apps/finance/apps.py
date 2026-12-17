from __future__ import annotations

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class FinanceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.finance"
    verbose_name = _("Finance")

    def ready(self) -> None:
        from apps.core import hooks
        from apps.finance.services.invoices import (
            customer_outstanding,
            dashboard_finance_attention,
            generate_draft_invoice,
            job_payment_status,
        )

        hooks.register("job_completed", generate_draft_invoice)
        hooks.register("job_payment_status", job_payment_status)
        hooks.register("customer_outstanding", customer_outstanding)
        hooks.register("dashboard_finance_attention", dashboard_finance_attention)

        def job_invoice(job):
            from apps.finance.models import Invoice

            return (
                Invoice.objects.filter(job=job)
                .exclude(status=Invoice.Status.VOID)
                .select_related("customer", "job")
                .first()
            )

        hooks.register("job_invoice", job_invoice)
