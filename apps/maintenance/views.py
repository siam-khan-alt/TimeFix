from __future__ import annotations

from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods

from apps.core.htmx import is_htmx
from apps.core.permissions import owner_required
from apps.customers.models import Customer
from apps.maintenance.forms import MaintenancePlanFilterForm, MaintenancePlanForm
from apps.maintenance.models import MaintenancePlan
from apps.maintenance.services import (
    MaintenanceError,
    create_plan,
    update_plan,
)


@owner_required
@require_GET
def plan_list(request):
    form = MaintenancePlanFilterForm(request.GET or None)
    plans = MaintenancePlan.objects.select_related("customer")
    today = timezone.localdate()
    if form.is_valid():
        query = form.cleaned_data.get("q")
        status = form.cleaned_data.get("status")
        if query:
            plans = plans.filter(
                Q(title__icontains=query)
                | Q(customer__name__icontains=query)
                | Q(customer__phone__icontains=query)
            )
        if status == "active":
            plans = plans.filter(is_active=True, end_date__gte=today)
        elif status == "visit_due":
            plans = plans.filter(
                is_active=True,
                end_date__gte=today,
                next_visit_date__lte=today + timedelta(days=30),
            )
        elif status == "ending_soon":
            plans = plans.filter(
                is_active=True,
                end_date__gte=today,
                end_date__lte=today + timedelta(days=30),
            )
        elif status == "expired":
            plans = plans.filter(end_date__lt=today)
        elif status == "inactive":
            plans = plans.filter(is_active=False, end_date__gte=today)
    plans = plans.order_by(F("next_visit_date").asc(nulls_last=True), "end_date", "id")
    paginator = Paginator(plans, 25)
    page = paginator.get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    context = {
        "form": form,
        "page_obj": page,
        "total": paginator.count,
        "querystring": query.urlencode(),
    }
    if is_htmx(request):
        context["oob_counts"] = True
        return render(request, "maintenance/_plan_results.html", context)
    return render(request, "maintenance/list.html", context)


@owner_required
@require_GET
def plan_detail(request, pk: int):
    plan = get_object_or_404(
        MaintenancePlan.objects.select_related("customer", "created_by"), pk=pk
    )
    related_jobs = plan.jobs.order_by("-scheduled_start", "-created_at")[:10]
    return render(
        request,
        "maintenance/detail.html",
        {"plan": plan, "related_jobs": related_jobs},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def plan_create(request):
    initial = {}
    customer_param = request.GET.get("customer", "").strip()
    if (
        customer_param.isdigit()
        and Customer.objects.filter(pk=customer_param, is_active=True).exists()
    ):
        initial["customer"] = customer_param
    form = MaintenancePlanForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            plan = create_plan(
                customer=data["customer"],
                title=data["title"],
                start_date=data["start_date"],
                end_date=data["end_date"],
                visit_interval_days=data["visit_interval_days"],
                next_visit_date=data.get("next_visit_date"),
                notes=data.get("notes", ""),
                is_active=data.get("is_active", True),
                actor=request.user,
                request=request,
            )
        except MaintenanceError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Maintenance plan created."))
            return redirect("maintenance:detail", pk=plan.pk)
    return render(
        request,
        "maintenance/form.html",
        {"form": form, "title": _("New maintenance plan"), "is_edit": False},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def plan_edit(request, pk: int):
    plan = get_object_or_404(MaintenancePlan, pk=pk)
    form = MaintenancePlanForm(request.POST or None, instance=plan)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            plan = update_plan(
                plan,
                title=data["title"],
                start_date=data["start_date"],
                end_date=data["end_date"],
                visit_interval_days=data["visit_interval_days"],
                next_visit_date=data.get("next_visit_date"),
                notes=data.get("notes", ""),
                is_active=data.get("is_active", True),
                actor=request.user,
                request=request,
            )
        except MaintenanceError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Maintenance plan updated."))
            return redirect("maintenance:detail", pk=plan.pk)
    return render(
        request,
        "maintenance/form.html",
        {
            "form": form,
            "plan": plan,
            "title": _("Edit maintenance plan"),
            "is_edit": True,
        },
    )
