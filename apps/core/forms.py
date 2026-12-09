from __future__ import annotations

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.core.models import BusinessSettings, Employee, User, normalize_phone


class PhoneLoginForm(AuthenticationForm):
    username = forms.CharField(
        label=_("Phone number"),
        widget=forms.TextInput(
            attrs={"type": "tel", "autocomplete": "username", "inputmode": "tel"}
        ),
    )
    password = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def clean_username(self):
        try:
            return normalize_phone(self.cleaned_data["username"])
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "email", "theme_preference", "language"]
        widgets = {"email": forms.EmailInput(attrs={"autocomplete": "email"})}


class StaffUserForm(forms.ModelForm):
    password1 = forms.CharField(label=_("Password"), widget=forms.PasswordInput, min_length=10)
    password2 = forms.CharField(label=_("Confirm password"), widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ["full_name", "phone", "email", "role"]
        widgets = {"phone": forms.TextInput(attrs={"type": "tel", "inputmode": "tel"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [
            (User.Role.OWNER, _("Owner")),
            (User.Role.TECHNICIAN, _("Technician")),
        ]

    def clean_phone(self):
        try:
            return normalize_phone(self.cleaned_data["phone"])
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", _("The two passwords do not match."))
        if password1:
            from django.contrib.auth.password_validation import validate_password

            try:
                validate_password(password1, self.instance)
            except ValidationError as error:
                self.add_error("password1", error)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class OwnerPasswordResetForm(forms.Form):
    new_password1 = forms.CharField(
        label=_("New password"), widget=forms.PasswordInput, min_length=10
    )
    new_password2 = forms.CharField(label=_("Confirm new password"), widget=forms.PasswordInput)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        first = cleaned.get("new_password1")
        second = cleaned.get("new_password2")
        if first and second and first != second:
            self.add_error("new_password2", _("The two passwords do not match."))
        if first:
            from django.contrib.auth.password_validation import validate_password

            try:
                validate_password(first, self.user)
            except ValidationError as error:
                self.add_error("new_password1", error)
        return cleaned


class BusinessSettingsForm(forms.ModelForm):
    class Meta:
        model = BusinessSettings
        fields = [
            "business_name",
            "owner_name",
            "phone",
            "alt_phone",
            "email",
            "address",
            "default_language",
            "default_theme",
            "daily_job_limit",
            "buffer_minutes",
            "default_job_duration_minutes",
            "working_hours_start",
            "working_hours_end",
            "arrival_grace_minutes",
            "invoice_due_days",
            "follow_up_default_days",
            "invoice_footer",
            "quotation_terms",
        ]
        widgets = {
            "working_hours_start": forms.TimeInput(attrs={"type": "time"}),
            "working_hours_end": forms.TimeInput(attrs={"type": "time"}),
            "address": forms.Textarea(attrs={"rows": 2}),
        }

    def _range(self, field: str, low: int, high: int):
        value = self.cleaned_data.get(field)
        if value is not None and not (low <= value <= high):
            raise ValidationError(
                _("Enter a value between %(low)s and %(high)s.") % {"low": low, "high": high}
            )
        return value

    def clean_daily_job_limit(self):
        return self._range("daily_job_limit", 1, 50)

    def clean_phone(self):
        value = self.cleaned_data.get("phone")
        if not value:
            return ""
        try:
            return normalize_phone(value)
        except ValueError as error:
            raise ValidationError(str(error)) from error

    def clean_alt_phone(self):
        value = self.cleaned_data.get("alt_phone")
        if not value:
            return ""
        try:
            return normalize_phone(value)
        except ValueError as error:
            raise ValidationError(str(error)) from error

    def clean_buffer_minutes(self):
        return self._range("buffer_minutes", 0, 240)

    def clean_default_job_duration_minutes(self):
        return self._range("default_job_duration_minutes", 15, 480)

    def clean_arrival_grace_minutes(self):
        return self._range("arrival_grace_minutes", 0, 120)

    def clean_invoice_due_days(self):
        return self._range("invoice_due_days", 0, 90)

    def clean_follow_up_default_days(self):
        return self._range("follow_up_default_days", 0, 90)

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("working_hours_start")
        end = cleaned.get("working_hours_end")
        if start and end and start >= end:
            self.add_error("working_hours_end", _("Working hours must end after they start."))
        return cleaned


class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = [
            "full_name",
            "phone",
            "user",
            "designation",
            "employment_type",
            "joined_on",
            "can_be_assigned_jobs",
            "is_active",
            "notes",
        ]
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel", "inputmode": "tel"}),
            "joined_on": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].queryset = User.objects.filter(is_active=True).exclude(
            role=User.Role.ACCOUNTS
        )
        self.fields["user"].help_text = _("Optional login account for this employee.")

    def clean_phone(self):
        value = self.cleaned_data.get("phone")
        if not value:
            return ""
        try:
            return normalize_phone(value)
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error
