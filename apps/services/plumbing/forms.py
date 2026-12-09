from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import PlumbingJobInfo


class PlumbingJobInfoForm(forms.ModelForm):
    class Meta:
        model = PlumbingJobInfo
        fields = [
            "issue_type",
            "pipe_material",
            "leak_location",
            "water_pressure",
            "pressure_test_result",
            "notes",
        ]
        labels = {
            "issue_type": _("Issue type"),
            "pipe_material": _("Pipe material"),
            "leak_location": _("Leak location"),
            "water_pressure": _("Water pressure"),
            "pressure_test_result": _("Pressure test result"),
            "notes": _("Notes"),
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "issue_type": forms.TextInput(
                attrs={"placeholder": _("e.g. leak, blockage, installation")}
            ),
            "pipe_material": forms.TextInput(attrs={"placeholder": _("e.g. PVC, PPR, GI")}),
        }
