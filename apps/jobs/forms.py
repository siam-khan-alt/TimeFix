from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.catalog.models import ServiceCatalogItem, ServiceModule
from apps.core.models import Employee
from apps.customers.models import Customer, CustomerAddress
from apps.jobs.models import Job, JobAttachment, JobPart, JobTask
from apps.jobs.services.attachments import validate_attachment_file
from apps.jobs.services.exceptions import WorkflowError

DATETIME_FORMAT = "%Y-%m-%dT%H:%M"
DATETIME_INPUT_FORMATS = ["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"]


class JobForm(forms.Form):
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_active=True), label=_("Customer")
    )
    service_address = forms.ModelChoiceField(
        queryset=CustomerAddress.objects.none(),
        required=False,
        label=_("Service address"),
        help_text=_("Leave blank to use the customer's primary address."),
    )
    service_module = forms.ModelChoiceField(
        queryset=ServiceModule.objects.filter(is_enabled=True), label=_("Service module")
    )
    catalog_item = forms.ModelChoiceField(
        queryset=ServiceCatalogItem.objects.filter(is_active=True),
        required=False,
        label=_("Catalog item"),
    )
    problem_description = forms.CharField(
        label=_("Problem description"), widget=forms.Textarea(attrs={"rows": 3})
    )
    source = forms.ChoiceField(label=_("Source"), choices=Job.Source.choices)
    priority = forms.ChoiceField(label=_("Priority"), choices=Job.Priority.choices)
    scheduled_start = forms.DateTimeField(
        required=False,
        label=_("Scheduled start"),
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(format=DATETIME_FORMAT, attrs={"type": "datetime-local"}),
    )
    estimated_duration_minutes = forms.IntegerField(
        min_value=15, max_value=480, label=_("Estimated duration (minutes)")
    )
    assigned_technician = forms.ModelChoiceField(
        queryset=Employee.objects.filter(is_active=True, can_be_assigned_jobs=True),
        required=False,
        label=_("Assigned technician"),
    )
    status = forms.ChoiceField(
        label=_("Status"),
        choices=[(Job.Status.REQUESTED, _("Requested")), (Job.Status.CONFIRMED, _("Confirmed"))],
    )
    labor_charge = forms.DecimalField(
        min_value=0, max_digits=12, decimal_places=2, initial=0, label=_("Labor charge")
    )
    other_charge = forms.DecimalField(
        min_value=0, max_digits=12, decimal_places=2, initial=0, label=_("Other charge")
    )
    discount_amount = forms.DecimalField(
        min_value=0, max_digits=12, decimal_places=2, initial=0, label=_("Discount")
    )
    is_warranty = forms.BooleanField(required=False, label=_("Warranty visit"))
    warranty_of_job = forms.ModelChoiceField(
        queryset=Job.objects.none(), required=False, label=_("Warranty of job")
    )
    warranty_note = forms.CharField(
        required=False,
        label=_("Warranty note"),
        help_text=_("Required when the original warranty has expired."),
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    internal_notes = forms.CharField(
        required=False, label=_("Internal notes"), widget=forms.Textarea(attrs={"rows": 2})
    )
    customer_visible_notes = forms.CharField(
        required=False,
        label=_("Customer visible notes"),
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    allow_override = forms.BooleanField(required=False, label=_("Use an owner schedule override"))
    override_reason = forms.CharField(
        required=False, label=_("Override reason"), widget=forms.Textarea(attrs={"rows": 2})
    )
    backdate_reason = forms.CharField(
        required=False,
        label=_("Backdate reason"),
        help_text=_("Required only when scheduling in the past."),
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        data = self.data if self.is_bound else None
        customer_id = data.get("customer") if data else None
        if customer_id:
            self.fields["service_address"].queryset = CustomerAddress.objects.filter(
                customer_id=customer_id, is_active=True
            )
            self.fields["warranty_of_job"].queryset = Job.objects.filter(
                customer_id=customer_id, status=Job.Status.COMPLETED
            ).order_by("-completed_at")
        module_id = data.get("service_module") if data else None
        if module_id:
            self.fields["catalog_item"].queryset = ServiceCatalogItem.objects.filter(
                module_id=module_id, is_active=True
            )

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        address = cleaned.get("service_address")
        module = cleaned.get("service_module")
        catalog_item = cleaned.get("catalog_item")
        start = cleaned.get("scheduled_start")
        status = cleaned.get("status")
        if address and customer and address.customer_id != customer.id:
            self.add_error("service_address", _("This address belongs to another customer."))
        if catalog_item and module and catalog_item.module_id != module.id:
            self.add_error("catalog_item", _("This catalog item belongs to another module."))
        if status == Job.Status.CONFIRMED and not start:
            self.add_error("scheduled_start", _("A confirmed job needs a scheduled start."))
        if cleaned.get("is_warranty") and not cleaned.get("warranty_of_job"):
            self.add_error("warranty_of_job", _("Select the original job for this warranty visit."))
        return cleaned


class RescheduleForm(forms.Form):
    scheduled_start = forms.DateTimeField(
        label=_("New scheduled start"),
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(format=DATETIME_FORMAT, attrs={"type": "datetime-local"}),
    )
    estimated_duration_minutes = forms.IntegerField(
        min_value=15, max_value=480, label=_("Estimated duration (minutes)")
    )
    assigned_technician = forms.ModelChoiceField(
        queryset=Employee.objects.filter(is_active=True, can_be_assigned_jobs=True),
        required=False,
        label=_("Assigned technician"),
    )
    reason = forms.CharField(label=_("Reschedule reason"), widget=forms.Textarea(attrs={"rows": 2}))
    allow_override = forms.BooleanField(required=False, label=_("Use an owner schedule override"))
    override_reason = forms.CharField(
        required=False, label=_("Override reason"), widget=forms.Textarea(attrs={"rows": 2})
    )
    backdate_reason = forms.CharField(
        required=False, label=_("Backdate reason"), widget=forms.Textarea(attrs={"rows": 2})
    )


class JobDetailsForm(forms.Form):
    problem_description = forms.CharField(
        label=_("Problem description"), widget=forms.Textarea(attrs={"rows": 3})
    )
    diagnosis = forms.CharField(
        required=False, label=_("Diagnosis"), widget=forms.Textarea(attrs={"rows": 3})
    )
    work_performed = forms.CharField(
        required=False, label=_("Work performed"), widget=forms.Textarea(attrs={"rows": 3})
    )
    internal_notes = forms.CharField(
        required=False, label=_("Internal notes"), widget=forms.Textarea(attrs={"rows": 2})
    )
    customer_visible_notes = forms.CharField(
        required=False,
        label=_("Customer visible notes"),
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    priority = forms.ChoiceField(label=_("Priority"), choices=Job.Priority.choices)
    source = forms.ChoiceField(label=_("Source"), choices=Job.Source.choices)
    labor_charge = forms.DecimalField(
        min_value=0, max_digits=12, decimal_places=2, label=_("Labor charge")
    )
    other_charge = forms.DecimalField(
        min_value=0, max_digits=12, decimal_places=2, label=_("Other charge")
    )
    discount_amount = forms.DecimalField(
        min_value=0, max_digits=12, decimal_places=2, label=_("Discount")
    )
    reason = forms.CharField(
        required=False,
        label=_("Correction reason"),
        help_text=_("Required for completed-job corrections."),
    )


class StatusActionForm(forms.Form):
    reason = forms.CharField(
        required=False, label=_("Reason"), widget=forms.Textarea(attrs={"rows": 2})
    )
    delay_reason = forms.CharField(
        required=False, label=_("Delay reason"), widget=forms.Textarea(attrs={"rows": 2})
    )
    correction_reason = forms.CharField(
        required=False,
        label=_("Owner correction reason"),
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    work_performed = forms.CharField(
        required=False, label=_("Work performed"), widget=forms.Textarea(attrs={"rows": 3})
    )


class PartForm(forms.ModelForm):
    class Meta:
        model = JobPart
        fields = [
            "part_name",
            "brand",
            "model_spec",
            "quantity",
            "unit",
            "purchaser",
            "estimated_unit_price",
            "actual_unit_price",
            "customer_unit_price",
            "purchased_on",
            "notes",
        ]
        widgets = {
            "purchased_on": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, include_prices=True, **kwargs):
        super().__init__(*args, **kwargs)
        price_fields = ["estimated_unit_price", "actual_unit_price", "customer_unit_price"]
        if not include_prices:
            for field in price_fields:
                self.fields.pop(field, None)
        else:
            for field in price_fields:
                self.fields[field].widget.attrs.update({"min": "0", "step": "0.01"})

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity <= 0:
            raise forms.ValidationError(_("Quantity must be greater than zero."))
        return quantity


class TaskForm(forms.ModelForm):
    class Meta:
        model = JobTask
        fields = ["label", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}


class JobAttachmentForm(forms.ModelForm):
    class Meta:
        model = JobAttachment
        fields = ["kind", "file", "notes"]
        widgets = {
            "file": forms.ClearableFileInput(
                attrs={
                    "accept": (
                        ".jpg,.jpeg,.png,.webp,.pdf,image/jpeg,image/png,image/webp,application/pdf"
                    )
                }
            ),
            "notes": forms.TextInput(attrs={"maxlength": 255}),
        }
        labels = {
            "kind": _("Attachment type"),
            "file": _("File"),
            "notes": _("Attachment notes"),
        }

    def clean(self):
        cleaned = super().clean()
        uploaded_file = cleaned.get("file")
        kind = cleaned.get("kind")
        if uploaded_file and kind:
            try:
                validate_attachment_file(uploaded_file, kind)
            except WorkflowError as error:
                self.add_error("file", str(error))
        return cleaned


class JobFilterForm(forms.Form):
    DATE_CHOICES = [
        ("", _("All dates")),
        ("today", _("Today")),
        ("week", _("This week")),
        ("month", _("This month")),
        ("custom", _("Custom range")),
    ]
    q = forms.CharField(
        required=False,
        label=_("Search"),
        widget=forms.SearchInput(attrs={"placeholder": _("Job number, customer, phone")}),
    )
    date = forms.ChoiceField(required=False, label=_("Date"), choices=DATE_CHOICES)
    date_from = forms.DateField(
        required=False, label=_("From"), widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        required=False, label=_("To"), widget=forms.DateInput(attrs={"type": "date"})
    )
    status = forms.ChoiceField(
        required=False,
        label=_("Status"),
        choices=[("", _("All statuses")), *Job.Status.choices],
    )
    module = forms.ModelChoiceField(
        required=False, queryset=ServiceModule.objects.all(), label=_("Module")
    )
    priority = forms.ChoiceField(
        required=False,
        label=_("Priority"),
        choices=[("", _("All priorities")), *Job.Priority.choices],
    )
    technician = forms.ChoiceField(required=False, label=_("Technician"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["technician"].choices = [
            ("", _("All technicians")),
            ("unassigned", _("Unassigned")),
            *[
                (str(employee.pk), employee.full_name)
                for employee in Employee.objects.order_by("full_name")
            ],
        ]
