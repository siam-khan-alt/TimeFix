from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.models import normalize_phone
from apps.customers.models import Customer, CustomerAddress


class CustomerForm(forms.ModelForm):
    confirm_duplicate = forms.BooleanField(
        required=False,
        label=_("I understand a similar customer already exists"),
    )

    class Meta:
        model = Customer
        fields = ["name", "phone", "alt_phone", "email", "notes"]
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel", "inputmode": "tel"}),
            "alt_phone": forms.TextInput(attrs={"type": "tel", "inputmode": "tel"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_phone(self):
        try:
            return normalize_phone(self.cleaned_data["phone"])
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error

    def clean_alt_phone(self):
        value = self.cleaned_data.get("alt_phone")
        if not value:
            return ""
        try:
            return normalize_phone(value)
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error


class CustomerAddressForm(forms.ModelForm):
    class Meta:
        model = CustomerAddress
        fields = [
            "label",
            "address_line",
            "area",
            "city",
            "landmark",
            "is_primary",
            "is_active",
            "notes",
        ]
        widgets = {
            "address_line": forms.Textarea(attrs={"rows": 2}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }


class CustomerSearchForm(forms.Form):
    q = forms.CharField(
        required=False,
        label=_("Search"),
        widget=forms.SearchInput(
            attrs={"placeholder": _("Name, phone or area"), "autocomplete": "off"}
        ),
    )
    status = forms.ChoiceField(
        required=False,
        label=_("Status"),
        choices=[("", _("All")), ("active", _("Active")), ("archived", _("Archived"))],
    )
