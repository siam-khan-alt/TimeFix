from __future__ import annotations

from decimal import Decimal

from django import forms
from django.forms import inlineformset_factory
from django.utils.translation import gettext_lazy as _

from apps.core.models import Employee
from apps.finance.models import Invoice, InvoiceLine, Payment, Quotation, QuotationLine


class QuotationForm(forms.ModelForm):
    class Meta:
        model = Quotation
        fields = [
            "customer",
            "job",
            "issue_date",
            "valid_until",
            "discount_amount",
            "notes",
            "terms",
        ]
        labels = {
            "customer": _("Customer"),
            "job": _("Related job"),
            "issue_date": _("Issue date"),
            "valid_until": _("Valid until"),
            "discount_amount": _("Discount"),
            "notes": _("Notes"),
            "terms": _("Terms"),
        }
        widgets = {
            "issue_date": forms.DateInput(attrs={"type": "date"}),
            "valid_until": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
            "terms": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, lock_customer: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["job"].queryset = self.fields["job"].queryset.select_related("customer")
        self.fields["job"].required = False
        if lock_customer:
            self.fields["customer"].disabled = True

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        job = cleaned.get("job")
        issue_date = cleaned.get("issue_date")
        valid_until = cleaned.get("valid_until")
        if job and customer and job.customer_id != customer.pk:
            self.add_error("job", _("The selected job does not belong to this customer."))
        if issue_date and valid_until and valid_until < issue_date:
            self.add_error("valid_until", _("Valid until cannot be before the issue date."))
        return cleaned


class QuotationLineForm(forms.ModelForm):
    class Meta:
        model = QuotationLine
        fields = ["description", "quantity", "unit_price"]
        labels = {
            "description": _("Description"),
            "quantity": _("Quantity"),
            "unit_price": _("Unit price"),
        }
        widgets = {
            "description": forms.TextInput(
                attrs={"placeholder": _("e.g. AC servicing, gas refill")}
            ),
            "quantity": forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
            "unit_price": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
        }

    def clean_quantity(self):
        quantity = self.cleaned_data.get("quantity")
        if quantity is not None and quantity <= 0:
            raise forms.ValidationError(_("Quantity must be greater than zero."))
        return quantity

    def clean_unit_price(self):
        price = self.cleaned_data.get("unit_price")
        if price is not None and price < 0:
            raise forms.ValidationError(_("Unit price cannot be negative."))
        return price


QuotationLineFormSet = inlineformset_factory(
    Quotation,
    QuotationLine,
    form=QuotationLineForm,
    extra=3,
    can_delete=True,
    min_num=0,
    validate_min=False,
)


class InvoiceEditForm(forms.ModelForm):
    class Meta:
        model = Invoice
        fields = ["discount_amount", "notes", "terms"]
        labels = {
            "discount_amount": _("Discount"),
            "notes": _("Notes"),
            "terms": _("Terms"),
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "terms": forms.Textarea(attrs={"rows": 3}),
        }


class InvoiceLineForm(forms.ModelForm):
    class Meta:
        model = InvoiceLine
        fields = ["kind", "description", "quantity", "unit_price"]
        labels = {
            "kind": _("Kind"),
            "description": _("Description"),
            "quantity": _("Quantity"),
            "unit_price": _("Unit price"),
        }
        widgets = {
            "quantity": forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
            "unit_price": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
        }

    def clean_quantity(self):
        quantity = self.cleaned_data.get("quantity")
        if quantity is not None and quantity <= 0:
            raise forms.ValidationError(_("Quantity must be greater than zero."))
        return quantity


InvoiceLineFormSet = inlineformset_factory(
    Invoice,
    InvoiceLine,
    form=InvoiceLineForm,
    extra=2,
    can_delete=True,
    min_num=0,
    validate_min=False,
)


class PaymentForm(forms.Form):
    amount = forms.DecimalField(
        label=_("Amount"), min_value=Decimal("0.01"), max_digits=12, decimal_places=2
    )
    method = forms.ChoiceField(label=_("Method"), choices=Payment.Method.choices)
    reference = forms.CharField(label=_("Reference"), required=False, max_length=100)
    paid_at = forms.DateTimeField(
        label=_("Paid at"),
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    received_by = forms.ModelChoiceField(
        label=_("Received by"), queryset=Employee.objects.all(), required=False
    )
    notes = forms.CharField(
        label=_("Notes"), required=False, widget=forms.Textarea(attrs={"rows": 2})
    )


class VoidInvoiceForm(forms.Form):
    reason = forms.CharField(label=_("Void reason"), widget=forms.Textarea(attrs={"rows": 2}))


class InvoiceFilterForm(forms.Form):
    q = forms.CharField(label=_("Search"), required=False, max_length=100)
    status = forms.ChoiceField(
        label=_("Status"),
        required=False,
        choices=[("", _("All statuses")), *Invoice.Status.choices],
    )
