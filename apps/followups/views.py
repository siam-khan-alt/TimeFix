from __future__ import annotations

from datetime import date, timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.htmx import is_htmx
from apps.core.models import BusinessSettings
from apps.core.permissions import owner_required
from apps.followups.forms import (
    ComplaintFilterForm,
    ComplaintForm,
    ComplaintStatusForm,
    CompleteFollowUpForm,
    ContactLogForm,
    FeedbackForm,
    FollowUpFilterForm,
    FollowUpForm,
    SkipFollowUpForm,
)
from apps.followups.models import Complaint, FollowUp
from apps.followups.services import (
    FollowUpError,
    complete_follow_up,
    create_complaint,
    create_follow_up,
    log_contact,
    record_feedback,
    skip_follow_up,
    update_complaint_status,
)
from apps.jobs.models import Job


def _parse_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


@owner_required
@require_GET
def followup_list(request):
    form = FollowUpFilterForm(request.GET or None)
    follow_ups = FollowUp.objects.select_related("customer", "job", "assigned_to")
    scope = "pending"
    if form.is_valid():
        scope = form.cleaned_data.get("scope") or "pending"
        query = form.cleaned_data.get("q")
        follow_up_type = form.cleaned_data.get("follow_up_type")
        if query:
            follow_ups = follow_ups.filter(
                Q(customer__name__icontains=query)
                | Q(customer__phone__icontains=query)
                | Q(job__job_number__icontains=query)
            )
        if follow_up_type:
            follow_ups = follow_ups.filter(follow_up_type=follow_up_type)
    today = timezone.localdate()
    if scope == "overdue":
        follow_ups = follow_ups.filter(status=FollowUp.Status.PENDING, due_date__lt=today)
    elif scope == "today":
        follow_ups = follow_ups.filter(status=FollowUp.Status.PENDING, due_date=today)
    elif scope == "completed":
        follow_ups = follow_ups.filter(status=FollowUp.Status.COMPLETED)
    elif scope == "pending":
        follow_ups = follow_ups.filter(status=FollowUp.Status.PENDING)
    order = ["due_date", "id"] if scope != "completed" else ["-completed_at", "-id"]
    paginator = Paginator(follow_ups.order_by(*order), 25)
    page = paginator.get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    context = {
        "form": form,
        "page_obj": page,
        "total": paginator.count,
        "scope": scope,
        "querystring": query.urlencode(),
        "overdue_count": FollowUp.objects.filter(
            status=FollowUp.Status.PENDING, due_date__lt=today
        ).count(),
    }
    if is_htmx(request):
        context["oob_counts"] = True
        return render(request, "followups/_followup_results.html", context)
    return render(request, "followups/list.html", context)


@owner_required
@require_http_methods(["GET", "POST"])
def followup_create(request):
    initial = {}
    today = timezone.localdate()
    job_id = request.GET.get("job", "").strip()
    customer_id = request.GET.get("customer", "").strip()
    if job_id.isdigit():
        initial["job"] = int(job_id)
    if customer_id.isdigit():
        initial["customer"] = int(customer_id)
    due = _parse_date(request.GET.get("due", ""))
    if due is None and job_id.isdigit():
        job = Job.objects.filter(pk=int(job_id)).first()
        if job is not None and job.completed_at:
            offset = BusinessSettings.get_solo().follow_up_default_days
            due = timezone.localdate(job.completed_at) + timedelta(days=offset)
    initial["due_date"] = due or today
    follow_up_type = request.GET.get("type", "")
    if follow_up_type in FollowUp.Type.values:
        initial["follow_up_type"] = follow_up_type

    form = FollowUpForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            create_follow_up(
                customer=form.cleaned_data["customer"],
                due_date=form.cleaned_data["due_date"],
                follow_up_type=form.cleaned_data["follow_up_type"],
                job=form.cleaned_data.get("job"),
                contact_method=form.cleaned_data["contact_method"],
                assigned_to=form.cleaned_data.get("assigned_to"),
                actor=request.user,
                request=request,
            )
        except FollowUpError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Follow-up created."))
            return redirect("followups:list")
    return render(
        request,
        "followups/form.html",
        {"form": form, "title": _("New follow-up"), "back_url": "followups:list"},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def followup_complete(request, pk: int):
    follow_up = get_object_or_404(FollowUp.objects.select_related("customer", "job"), pk=pk)
    form = CompleteFollowUpForm(
        request.POST or None, initial={"contact_method": follow_up.contact_method}
    )
    if request.method == "POST" and form.is_valid():
        try:
            complete_follow_up(
                follow_up,
                outcome=form.cleaned_data["outcome"],
                contact_method=form.cleaned_data.get("contact_method"),
                actor=request.user,
                request=request,
            )
        except FollowUpError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Follow-up completed and the contact was logged."))
            return redirect("followups:list")
    return render(
        request,
        "followups/complete.html",
        {"follow_up": follow_up, "form": form},
    )


@owner_required
@require_POST
def followup_skip(request, pk: int):
    follow_up = get_object_or_404(FollowUp, pk=pk)
    form = SkipFollowUpForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Enter a reason to skip this follow-up."))
        return redirect("followups:complete", pk=follow_up.pk)
    try:
        skip_follow_up(
            follow_up, reason=form.cleaned_data["reason"], actor=request.user, request=request
        )
    except FollowUpError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _("Follow-up skipped."))
    return redirect("followups:list")


@owner_required
@require_http_methods(["GET", "POST"])
def contact_log_create(request):
    initial = {}
    customer_id = request.GET.get("customer", "").strip()
    if customer_id.isdigit():
        initial["customer"] = int(customer_id)
    job_id = request.GET.get("job", "").strip()
    if job_id.isdigit():
        initial["job"] = int(job_id)
    form = ContactLogForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            log_contact(
                customer=form.cleaned_data["customer"],
                channel=form.cleaned_data["channel"],
                direction=form.cleaned_data["direction"],
                summary=form.cleaned_data["summary"],
                job=form.cleaned_data.get("job"),
                outcome=form.cleaned_data.get("outcome", ""),
                contacted_at=form.cleaned_data.get("contacted_at"),
                actor=request.user,
                request=request,
            )
        except FollowUpError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Contact logged."))
            customer = form.cleaned_data["customer"]
            return redirect("customers:detail", pk=customer.pk)
    return render(
        request,
        "followups/contact_form.html",
        {"form": form, "title": _("Log contact")},
    )


@owner_required
@require_GET
def complaint_list(request):
    form = ComplaintFilterForm(request.GET or None)
    complaints = Complaint.objects.select_related("customer", "job")
    if form.is_valid():
        query = form.cleaned_data.get("q")
        status = form.cleaned_data.get("status")
        severity = form.cleaned_data.get("severity")
        if query:
            complaints = complaints.filter(
                Q(customer__name__icontains=query)
                | Q(customer__phone__icontains=query)
                | Q(description__icontains=query)
                | Q(job__job_number__icontains=query)
            )
        if status:
            complaints = complaints.filter(status=status)
        if severity:
            complaints = complaints.filter(severity=severity)
    paginator = Paginator(complaints, 25)
    page = paginator.get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    context = {
        "form": form,
        "page_obj": page,
        "total": paginator.count,
        "querystring": query.urlencode(),
        "open_count": Complaint.objects.exclude(
            status__in=[Complaint.Status.RESOLVED, Complaint.Status.CLOSED]
        ).count(),
    }
    if is_htmx(request):
        context["oob_counts"] = True
        return render(request, "followups/_complaint_results.html", context)
    return render(request, "followups/complaint_list.html", context)


@owner_required
@require_http_methods(["GET", "POST"])
def complaint_create(request):
    initial = {}
    customer_id = request.GET.get("customer", "").strip()
    if customer_id.isdigit():
        initial["customer"] = int(customer_id)
    job_id = request.GET.get("job", "").strip()
    if job_id.isdigit():
        initial["job"] = int(job_id)
    form = ComplaintForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            complaint = create_complaint(
                customer=form.cleaned_data["customer"],
                description=form.cleaned_data["description"],
                severity=form.cleaned_data["severity"],
                job=form.cleaned_data.get("job"),
                actor=request.user,
                request=request,
            )
        except FollowUpError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Complaint recorded."))
            return redirect("followups:complaint_detail", pk=complaint.pk)
    return render(
        request,
        "followups/complaint_form.html",
        {"form": form, "title": _("New complaint")},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def complaint_detail(request, pk: int):
    complaint = get_object_or_404(
        Complaint.objects.select_related("customer", "job", "resolved_by"), pk=pk
    )
    form = ComplaintStatusForm(
        request.POST or None,
        initial={
            "status": complaint.status,
            "resolution_notes": complaint.resolution_notes,
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            complaint = update_complaint_status(
                complaint,
                status=form.cleaned_data["status"],
                resolution_notes=form.cleaned_data.get("resolution_notes", ""),
                actor=request.user,
                request=request,
            )
        except FollowUpError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Complaint updated."))
            return redirect("followups:complaint_detail", pk=complaint.pk)
    return render(
        request,
        "followups/complaint_detail.html",
        {"complaint": complaint, "form": form},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def feedback_create(request):
    job_id = request.GET.get("job", "").strip()
    job = (
        get_object_or_404(Job.objects.select_related("customer"), pk=job_id)
        if job_id.isdigit()
        else None
    )
    if job is None:
        messages.error(request, _("Choose a job before recording feedback."))
        return redirect("jobs:list")
    existing = getattr(job, "feedback", None)
    if existing is not None:
        messages.info(request, _("Feedback is already recorded for this job."))
        return redirect("jobs:detail", pk=job.pk)
    form = FeedbackForm(request.POST or None, initial={"source": "phone"})
    if request.method == "POST" and form.is_valid():
        try:
            record_feedback(
                job,
                rating=form.cleaned_data["rating"],
                comments=form.cleaned_data.get("comments", ""),
                source=form.cleaned_data["source"],
                actor=request.user,
                request=request,
            )
        except FollowUpError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Feedback recorded."))
            return redirect("jobs:detail", pk=job.pk)
    return render(
        request,
        "followups/feedback_form.html",
        {"job": job, "form": form},
    )
