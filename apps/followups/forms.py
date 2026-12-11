from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.models import Employee
from apps.followups.models import Complaint, ContactLog, Feedback, FollowUp
from apps.jobs.models import Job


class FollowUpForm(forms.ModelForm):
    class Meta:
        model = FollowUp
        fields = [
            "customer",
            "job",
            "follow_up_type",
            "due_date",
            "contact_method",
            "assigned_to",
        ]
        labels = {
            "customer": _("Customer"),
            "job": _("Related job"),
            "follow_up_type": _("Type"),
            "due_date": _("Due date"),
            "contact_method": _("Contact method"),
            "assigned_to": _("Assigned to"),
        }
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["job"].required = False
        self.fields["job"].queryset = Job.objects.select_related("customer").order_by("-created_at")
        self.fields["assigned_to"].required = False
        self.fields["assigned_to"].queryset = Employee.objects.filter(is_active=True)

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        job = cleaned.get("job")
        if job is not None and customer is not None and job.customer_id != customer.pk:
            self.add_error("job", _("The selected job belongs to another customer."))
        return cleaned


class CompleteFollowUpForm(forms.Form):
    outcome = forms.CharField(
        label=_("Outcome"),
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_("What happened? This is saved in the contact log."),
    )
    contact_method = forms.ChoiceField(
        label=_("Contact method"), choices=FollowUp.Channel.choices, required=False
    )


class SkipFollowUpForm(forms.Form):
    reason = forms.CharField(label=_("Reason"), widget=forms.Textarea(attrs={"rows": 2}))


class ContactLogForm(forms.ModelForm):
    class Meta:
        model = ContactLog
        fields = [
            "customer",
            "job",
            "channel",
            "direction",
            "summary",
            "outcome",
            "contacted_at",
        ]
        labels = {
            "customer": _("Customer"),
            "job": _("Related job"),
            "channel": _("Channel"),
            "direction": _("Direction"),
            "summary": _("Summary"),
            "outcome": _("Outcome"),
            "contacted_at": _("Contacted at"),
        }
        widgets = {
            "summary": forms.Textarea(attrs={"rows": 3}),
            "contacted_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["job"].required = False
        self.fields["contacted_at"].required = False
        self.fields["job"].queryset = Job.objects.select_related("customer").order_by("-created_at")

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        job = cleaned.get("job")
        if job is not None and customer is not None and job.customer_id != customer.pk:
            self.add_error("job", _("The selected job belongs to another customer."))
        return cleaned


class ComplaintForm(forms.ModelForm):
    class Meta:
        model = Complaint
        fields = ["customer", "job", "description", "severity"]
        labels = {
            "customer": _("Customer"),
            "job": _("Related job"),
            "description": _("What went wrong?"),
            "severity": _("Severity"),
        }
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["job"].required = False
        self.fields["job"].queryset = Job.objects.select_related("customer").order_by("-created_at")

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        job = cleaned.get("job")
        if job is not None and customer is not None and job.customer_id != customer.pk:
            self.add_error("job", _("The selected job belongs to another customer."))
        return cleaned


class ComplaintStatusForm(forms.Form):
    status = forms.ChoiceField(label=_("Status"), choices=Complaint.Status.choices)
    resolution_notes = forms.CharField(
        label=_("Resolution notes"),
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_("Required before a complaint can be resolved or closed."),
    )


class FeedbackForm(forms.Form):
    rating = forms.ChoiceField(
        label=_("Rating"),
        choices=[(value, f"{value} / 5") for value in range(1, 6)],
    )
    comments = forms.CharField(
        label=_("Comments"), required=False, widget=forms.Textarea(attrs={"rows": 3})
    )
    source = forms.ChoiceField(label=_("Source"), choices=Feedback.Source.choices)


class FollowUpFilterForm(forms.Form):
    q = forms.CharField(label=_("Search"), required=False, max_length=100)
    scope = forms.ChoiceField(
        label=_("Show"),
        required=False,
        choices=[
            ("pending", _("Pending")),
            ("overdue", _("Overdue")),
            ("today", _("Due today")),
            ("completed", _("Completed")),
            ("all", _("All")),
        ],
        initial="pending",
    )
    follow_up_type = forms.ChoiceField(
        label=_("Type"),
        required=False,
        choices=[("", _("All types")), *FollowUp.Type.choices],
    )


class ComplaintFilterForm(forms.Form):
    q = forms.CharField(label=_("Search"), required=False, max_length=100)
    status = forms.ChoiceField(
        label=_("Status"),
        required=False,
        choices=[("", _("All statuses")), *Complaint.Status.choices],
    )
    severity = forms.ChoiceField(
        label=_("Severity"),
        required=False,
        choices=[("", _("All severities")), *Complaint.Severity.choices],
    )
