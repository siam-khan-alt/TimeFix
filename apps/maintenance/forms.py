from __future__ import annotations

from django import forms
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.customers.models import Customer
from apps.maintenance.models import MaintenancePlan


class MaintenancePlanForm(forms.ModelForm):
    class Meta:
        model = MaintenancePlan
        fields = [
            "customer",
            "title",
            "start_date",
            "end_date",
            "visit_interval_days",
            "next_visit_date",
            "notes",
            "is_active",
        ]
        labels = {
            "customer": _("Customer"),
            "title": _("Plan name"),
            "start_date": _("Start date"),
            "end_date": _("End date"),
            "visit_interval_days": _("Visit interval (days)"),
            "next_visit_date": _("Next visit date"),
            "notes": _("Notes"),
            "is_active": _("Active"),
        }
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "next_visit_date": forms.DateInput(attrs={"type": "date"}),
            "visit_interval_days": forms.NumberInput(attrs={"min": "1", "max": "365"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        customers = Customer.objects.filter(is_active=True)
        if self.instance and self.instance.pk:
            customers = Customer.objects.filter(Q(is_active=True) | Q(pk=self.instance.customer_id))
        self.fields["customer"].queryset = customers.order_by("name", "id")


class MaintenancePlanFilterForm(forms.Form):
    q = forms.CharField(label=_("Search"), required=False, max_length=100)
    status = forms.ChoiceField(
        label=_("Status"),
        required=False,
        choices=[
            ("", _("All statuses")),
            ("active", _("Active")),
            ("visit_due", _("Visit due")),
            ("ending_soon", _("Ending soon")),
            ("expired", _("Expired")),
            ("inactive", _("Inactive")),
        ],
    )
