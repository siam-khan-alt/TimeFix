from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import RefrigerationJobInfo


class RefrigerationJobInfoForm(forms.ModelForm):
    class Meta:
        model = RefrigerationJobInfo
        fields = [
            "appliance_type",
            "brand",
            "model",
            "gas_type",
            "pressure_readings",
            "leak_test_result",
            "compressor_check",
            "notes",
        ]
        labels = {
            "appliance_type": _("Appliance type"),
            "brand": _("Brand"),
            "model": _("Model"),
            "gas_type": _("Gas type"),
            "pressure_readings": _("Pressure readings"),
            "leak_test_result": _("Leak test result"),
            "compressor_check": _("Compressor check"),
            "notes": _("Notes"),
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "appliance_type": forms.TextInput(attrs={"placeholder": _("e.g. fridge, freezer")}),
            "gas_type": forms.TextInput(attrs={"placeholder": _("e.g. R134a, R600a")}),
        }
