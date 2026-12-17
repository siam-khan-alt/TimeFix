from __future__ import annotations

from decimal import Decimal

from django import forms
from django.forms import inlineformset_factory
from django.utils.translation import gettext_lazy as _

from apps.core.models import Employee
from apps.finance.models import (
    Expense,
    ExpenseCategory,
    Invoice,
    InvoiceLine,
    Payment,
    Quotation,
    QuotationLine,
)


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
        choices=[("", _("All statuses")), ("overdue", _("Overdue")), *Invoice.Status.choices],
    )


class ExpenseCategoryForm(forms.ModelForm):
    class Meta:
        model = ExpenseCategory
        fields = ["name", "is_active", "sort_order"]
        labels = {
            "name": _("Name"),
            "is_active": _("Active"),
            "sort_order": _("Sort order"),
        }
        widgets = {"sort_order": forms.NumberInput(attrs={"min": "0"})}


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = [
            "expense_date",
            "category",
            "amount",
            "method",
            "paid_to",
            "job",
            "employee",
            "equipment",
            "description",
        ]
        labels = {
            "expense_date": _("Date"),
            "category": _("Category"),
            "amount": _("Amount"),
            "method": _("Method"),
            "paid_to": _("Paid to"),
            "job": _("Related job"),
            "employee": _("Employee"),
            "equipment": _("Equipment"),
            "description": _("Description"),
        }
        widgets = {
            "expense_date": forms.DateInput(attrs={"type": "date"}),
            "amount": forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
            "description": forms.TextInput(
                attrs={"placeholder": _("e.g. Transport to Mirpur job")}
            ),
        }
        help_texts = {
            "job": _("Linking a job makes this a direct job cost."),
            "employee": _("For salary or advance payments."),
            "equipment": _("Optional link for tool or maintenance spending."),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.db.models import Q

        from apps.jobs.models import Job

        categories = ExpenseCategory.objects.filter(is_active=True)
        if self.instance.pk and self.instance.category_id:
            categories = ExpenseCategory.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.category_id)
            )
        self.fields["category"].queryset = categories
        self.fields["job"].required = False
        self.fields["employee"].required = False
        self.fields["job"].queryset = Job.objects.select_related("customer").order_by("-created_at")
        self.fields["employee"].queryset = Employee.objects.filter(is_active=True)
        self.fields["equipment"].required = False
        from apps.equipment.models import Equipment

        self.fields["equipment"].queryset = Equipment.objects.exclude(status="retired")

    def clean_amount(self):
        amount = self.cleaned_data.get("amount")
        if amount is not None and amount <= 0:
            raise forms.ValidationError(_("Amount must be greater than zero."))
        return amount


class ExpenseFilterForm(forms.Form):
    q = forms.CharField(label=_("Search"), required=False, max_length=100)
    category = forms.ModelChoiceField(
        label=_("Category"),
        queryset=ExpenseCategory.objects.all(),
        required=False,
        empty_label=_("All categories"),
    )
    scope = forms.ChoiceField(
        label=_("Type"),
        required=False,
        choices=[
            ("", _("All expenses")),
            ("direct", _("Direct job costs")),
            ("operating", _("Operating expenses")),
        ],
    )
    date_from = forms.DateField(
        label=_("From"), required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        label=_("To"), required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    def clean(self):
        cleaned = super().clean()
        date_from = cleaned.get("date_from")
        date_to = cleaned.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", _("The end date cannot be before the start date."))
        return cleaned


class SummaryPeriodForm(forms.Form):
    start = forms.DateField(
        label=_("From"), required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    end = forms.DateField(
        label=_("To"), required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start")
        end = cleaned.get("end")
        if start and end and end < start:
            self.add_error("end", _("The end date cannot be before the start date."))
        return cleaned
