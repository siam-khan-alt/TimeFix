from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.views import PasswordChangeView
from django.core.paginator import Paginator
from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import translation
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.forms import (
    BusinessSettingsForm,
    EmployeeForm,
    OwnerPasswordResetForm,
    PhoneLoginForm,
    ProfileForm,
    StaffUserForm,
)
from apps.core.models import AuditLog, BusinessSettings, Employee, User, normalize_phone
from apps.core.permissions import owner_required, staff_required
from apps.core.services.audit import record_audit, snapshot
from apps.core.services.auth import (
    ensure_role_group,
    is_login_blocked,
    record_login_failure,
)

SETTINGS_AUDITED_FIELDS = [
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
]


@require_GET
def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok", "version": settings.APP_VERSION})


@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    demo_login = {}
    if settings.DEBUG and settings.DEMO_LOGIN and settings.DEMO_LOGIN_PHONE:
        demo_login = {
            "demo_phone": settings.DEMO_LOGIN_PHONE,
            "demo_password": settings.DEMO_LOGIN_PASSWORD,
        }

    form = PhoneLoginForm(request, data=request.POST or None)
    if request.method == "POST":
        raw_phone = request.POST.get("username", "").strip()
        try:
            phone = normalize_phone(raw_phone) if raw_phone else raw_phone
        except ValueError:
            phone = raw_phone
        if phone and is_login_blocked(phone):
            form.add_error(
                None,
                _(
                    "Too many failed attempts. Wait a few minutes and "
                    "try again, or contact the owner."
                ),
            )
            form["username"].field.widget.attrs["readonly"] = True
            return render(request, "core/login.html", {"form": form, **demo_login})
        if form.is_valid():
            login(request, form.get_user())
            translation.activate(form.get_user().language)
            messages.success(request, _("Welcome back."))
            next_url = request.POST.get("next") or request.GET.get("next")
            return redirect(next_url or "dashboard")
        if phone:
            record_login_failure(phone, request)
            form.add_error(None, _("The phone number or password is incorrect."))
    return render(request, "core/login.html", {"form": form, **demo_login})


@require_POST
def logout_view(request):
    logout(request)
    messages.success(request, _("You have been signed out."))
    return redirect("login")


class PasswordChange(PasswordChangeView):
    template_name = "core/password_change.html"
    success_url = reverse_lazy("profile")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, _("Your password has been changed."))
        return response


@staff_required
@require_http_methods(["GET", "POST"])
def profile(request):
    form = ProfileForm(instance=request.user, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        translation.activate(request.user.language)
        messages.success(request, _("Profile updated."))
        return redirect("profile")
    return render(request, "core/profile.html", {"form": form})


@owner_required
@require_http_methods(["GET", "POST"])
def business_settings(request):
    settings_obj = BusinessSettings.get_solo()
    form = BusinessSettingsForm(instance=settings_obj, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        before = snapshot(settings_obj, SETTINGS_AUDITED_FIELDS)
        updated = form.save(commit=False)
        updated.updated_by = request.user
        updated.save()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="core.BusinessSettings",
            entity_id=1,
            actor=request.user,
            before=before,
            after=snapshot(updated, SETTINGS_AUDITED_FIELDS),
            request=request,
        )
        messages.success(request, _("Business settings saved."))
        return redirect("business_settings")
    return render(
        request,
        "core/settings.html",
        {"form": form, "settings_obj": settings_obj},
    )


@owner_required
@require_GET
def employee_list(request):
    employees = Employee.objects.select_related("user").all()
    return render(
        request,
        "core/employee_list.html",
        {"employees": employees},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def employee_create(request):
    form = EmployeeForm(data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        employee = form.save()
        record_audit(
            action=AuditLog.Action.CREATE,
            entity_type="core.Employee",
            entity_id=employee.pk,
            actor=request.user,
            after=snapshot(employee, ["full_name", "code", "phone", "user_id"]),
            request=request,
        )
        messages.success(request, _("Employee added."))
        return redirect("employee_list")
    return render(request, "core/employee_form.html", {"form": form, "title": _("Add employee")})


@owner_required
@require_http_methods(["GET", "POST"])
def employee_edit(request, pk: int):
    employee = get_object_or_404(Employee, pk=pk)
    before = snapshot(employee, ["full_name", "phone", "designation", "is_active", "user_id"])
    form = EmployeeForm(instance=employee, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        employee = form.save()
        record_audit(
            action=AuditLog.Action.UPDATE,
            entity_type="core.Employee",
            entity_id=employee.pk,
            actor=request.user,
            before=before,
            after=snapshot(employee, ["full_name", "phone", "designation", "is_active", "user_id"]),
            request=request,
        )
        messages.success(request, _("Employee updated."))
        return redirect("employee_list")
    return render(request, "core/employee_form.html", {"form": form, "title": _("Edit employee")})


@owner_required
@require_GET
def user_list(request):
    users = User.objects.prefetch_related("groups").order_by("full_name")
    return render(request, "core/user_list.html", {"users": users})


@owner_required
@require_http_methods(["GET", "POST"])
def user_create(request):
    form = StaffUserForm(data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        ensure_role_group(user)
        record_audit(
            action=AuditLog.Action.PERMISSION_CHANGE,
            entity_type="core.User",
            entity_id=user.pk,
            actor=request.user,
            after={"phone": user.phone, "full_name": user.full_name, "role": user.role},
            request=request,
        )
        messages.success(request, _("Login account created."))
        return redirect("user_list")
    return render(request, "core/user_form.html", {"form": form, "title": _("Add login account")})


@owner_required
@require_http_methods(["GET", "POST"])
def user_password_reset(request, pk: int):
    user = get_object_or_404(User, pk=pk)
    form = OwnerPasswordResetForm(data=request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        user.set_password(form.cleaned_data["new_password1"])
        user.save(update_fields=["password"])
        record_audit(
            action=AuditLog.Action.PERMISSION_CHANGE,
            entity_type="core.User",
            entity_id=user.pk,
            actor=request.user,
            reason="Owner reset password",
            request=request,
        )
        messages.success(request, _("Password reset. Existing sessions are invalidated."))
        return redirect("user_list")
    return render(
        request,
        "core/user_password_reset.html",
        {"form": form, "target_user": user},
    )


@staff_required
@require_GET
def more(request):
    return render(request, "core/more.html")


@owner_required
@require_GET
def audit_list(request):
    logs = AuditLog.objects.select_related("actor").all()
    action = request.GET.get("action", "")
    if action:
        logs = logs.filter(action=action)
    paginator = Paginator(logs, 50)
    page = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "core/audit_list.html",
        {
            "page_obj": page,
            "actions": AuditLog.Action.choices,
            "selected_action": action,
        },
    )


@require_GET
def offline(request):
    return render(request, "core/offline.html")


def bad_request(request, exception=None):
    return render(request, "errors/400.html", status=400)


def permission_denied(request, exception=None):
    return render(request, "errors/403.html", status=403)


def page_not_found(request, exception=None):
    return render(request, "errors/404.html", status=404)


def server_error(request):
    return render(request, "errors/500.html", status=500)
