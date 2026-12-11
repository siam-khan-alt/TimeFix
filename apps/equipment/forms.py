from __future__ import annotations

from decimal import Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.models import Employee
from apps.equipment.models import Equipment, EquipmentMaintenance


class EquipmentForm(forms.ModelForm):
    class Meta:
        model = Equipment
        fields = [
            "name",
            "category",
            "brand",
            "model",
            "serial_number",
            "purchase_date",
            "purchase_price",
            "condition",
            "notes",
        ]
        labels = {
            "name": _("Name"),
            "category": _("Category"),
            "brand": _("Brand"),
            "model": _("Model"),
            "serial_number": _("Serial number"),
            "purchase_date": _("Purchase date"),
            "purchase_price": _("Purchase price"),
            "condition": _("Condition"),
            "notes": _("Notes"),
        }
        widgets = {
            "purchase_date": forms.DateInput(attrs={"type": "date"}),
            "purchase_price": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_purchase_price(self):
        price = self.cleaned_data.get("purchase_price")
        if price is not None and price < 0:
            raise forms.ValidationError(_("Purchase price cannot be negative."))
        return price


class MaintenanceForm(forms.ModelForm):
    class Meta:
        model = EquipmentMaintenance
        fields = [
            "maintenance_type",
            "performed_on",
            "cost",
            "vendor",
            "description",
            "next_due_date",
        ]
        labels = {
            "maintenance_type": _("Type"),
            "performed_on": _("Performed on"),
            "cost": _("Cost"),
            "vendor": _("Vendor"),
            "description": _("Description"),
            "next_due_date": _("Next due date"),
        }
        widgets = {
            "performed_on": forms.DateInput(attrs={"type": "date"}),
            "next_due_date": forms.DateInput(attrs={"type": "date"}),
            "cost": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "description": forms.Textarea(attrs={"rows": 2}),
        }

    def clean_cost(self):
        cost = self.cleaned_data.get("cost")
        if cost is not None and cost < 0:
            raise forms.ValidationError(_("Cost cannot be negative."))
        return cost if cost is not None else Decimal("0")


class AssignForm(forms.Form):
    employee = forms.ModelChoiceField(label=_("Assign to"), queryset=Employee.objects.none())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = Employee.objects.filter(is_active=True)
        self.fields["employee"].required = False
        self.fields["employee"].empty_label = _("Nobody (mark available)")


class RetireForm(forms.Form):
    reason = forms.CharField(label=_("Retirement reason"), widget=forms.Textarea(attrs={"rows": 2}))


class EquipmentFilterForm(forms.Form):
    q = forms.CharField(label=_("Search"), required=False, max_length=100)
    status = forms.ChoiceField(
        label=_("Status"),
        required=False,
        choices=[("", _("All statuses")), *Equipment.Status.choices],
    )
    category = forms.ChoiceField(
        label=_("Category"),
        required=False,
        choices=[("", _("All categories")), *Equipment.Category.choices],
    )
