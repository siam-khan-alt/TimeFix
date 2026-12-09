from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import ElectricalJobInfo


class ElectricalJobInfoForm(forms.ModelForm):
    class Meta:
        model = ElectricalJobInfo
        fields = [
            "wiring_type",
            "circuit_points",
            "voltage_reading",
            "insulation_test_result",
            "safety_checks_done",
            "notes",
        ]
        labels = {
            "wiring_type": _("Wiring type"),
            "circuit_points": _("Circuit points"),
            "voltage_reading": _("Voltage reading"),
            "insulation_test_result": _("Insulation test result"),
            "safety_checks_done": _("Safety checks done"),
            "notes": _("Notes"),
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "wiring_type": forms.TextInput(attrs={"placeholder": _("e.g. concealed, surface")}),
        }
