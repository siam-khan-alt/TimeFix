from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import ACJobInfo


class ACJobInfoForm(forms.ModelForm):
    class Meta:
        model = ACJobInfo
        fields = [
            "unit_type",
            "tonnage",
            "gas_type",
            "service_kind",
            "pressure_readings",
            "cleaning_done",
            "electrical_check",
            "notes",
        ]
        labels = {
            "unit_type": _("Unit type"),
            "tonnage": _("Tonnage"),
            "gas_type": _("Gas type"),
            "service_kind": _("Service kind"),
            "pressure_readings": _("Pressure readings"),
            "cleaning_done": _("Cleaning done"),
            "electrical_check": _("Electrical check"),
            "notes": _("Notes"),
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "unit_type": forms.TextInput(attrs={"placeholder": _("e.g. split, window, cassette")}),
            "gas_type": forms.TextInput(attrs={"placeholder": _("e.g. R32, R410A, R22")}),
            "service_kind": forms.TextInput(
                attrs={"placeholder": _("e.g. install, service, repair, diagnose")}
            ),
        }
