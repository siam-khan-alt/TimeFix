from __future__ import annotations

from django import forms

from apps.catalog.models import ServiceCatalogItem, ServiceModule


class CatalogItemForm(forms.ModelForm):
    class Meta:
        model = ServiceCatalogItem
        fields = [
            "module",
            "name",
            "description",
            "default_duration_minutes",
            "default_labor_charge",
            "default_warranty_days",
            "is_active",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 2}),
            "default_labor_charge": forms.NumberInput(
                attrs={"min": "0", "step": "0.01", "inputmode": "decimal"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        modules = ServiceModule.objects.all()
        if self.instance and self.instance.pk:
            modules = ServiceModule.objects.filter(pk=self.instance.module_id)
        self.fields["module"].queryset = modules

    def clean_default_duration_minutes(self):
        value = self.cleaned_data["default_duration_minutes"]
        if not 15 <= value <= 480:
            raise forms.ValidationError("Duration must be between 15 and 480 minutes.")
        return value
