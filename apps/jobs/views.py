from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core import hooks
from apps.core.htmx import is_htmx
from apps.core.models import BusinessSettings
from apps.core.permissions import is_owner, owner_required, staff_required
from apps.customers.models import Customer
from apps.jobs.forms import (
    JobAttachmentForm,
    JobDetailsForm,
    JobFilterForm,
    JobForm,
    PartForm,
    RescheduleForm,
    StatusActionForm,
    TaskForm,
)
from apps.jobs.models import Job, JobAttachment, JobTask
from apps.jobs.services import jobs as job_services
from apps.jobs.services import scheduling
from apps.jobs.services.attachments import EXTENSION_TYPES, add_attachment
from apps.jobs.services.exceptions import SchedulingError, WorkflowError
from apps.jobs.services.lifecycle import job_is_late, transition_job
from apps.services import registry as service_registry


def _visible_jobs(user):
    queryset = Job.objects.select_related(
        "customer",
        "service_module",
        "catalog_item",
        "assigned_technician",
        "maintenance_plan",
    )
    if is_owner(user):
        return queryset
    employee = getattr(user, "employee", None)
    if employee is None:
        return queryset.none()
    return queryset.filter(assigned_technician=employee)


def _local_day_bounds(day):
    start = timezone.make_aware(datetime.combine(day, time.min))
    return start, start + timedelta(days=1)


@staff_required
@require_GET
def dashboard(request):
    settings_obj = BusinessSettings.get_solo()
    today = timezone.localdate()
    day_start, day_end = _local_day_bounds(today)
    now = timezone.now()
    jobs = _visible_jobs(request.user).filter(
        scheduled_start__gte=day_start, scheduled_start__lt=day_end
    )
    # Evaluate the day's schedule once; the template, the "next job" card and
    # the attention list all read the same rows.
    day_jobs = list(jobs.order_by("scheduled_start"))
    open_jobs = [job for job in day_jobs if job.status not in Job.TERMINAL_STATUSES]
    upcoming = [job for job in open_jobs if job.scheduled_start >= now]
    next_job = (upcoming or open_jobs or [None])[0]
    used = scheduling.capacity_used(today)
    remaining = max(settings_obj.daily_job_limit - used, 0)
    attention = []
    for job in day_jobs:
        if job_is_late(job, now):
            attention.append(("late", job))
        if job.schedule_override:
            attention.append(("override", job))
    unscheduled = _visible_jobs(request.user).filter(
        scheduled_start__isnull=True,
        status=Job.Status.REQUESTED,
    )[:5]
    completed_today = sum(1 for job in day_jobs if job.status == Job.Status.COMPLETED)
    attention_data = hooks.provide("dashboard_attention") or {}
    owner = is_owner(request.user)
    finance_attention = hooks.provide("dashboard_finance_attention") if owner else None
    maintenance_attention = hooks.provide("dashboard_maintenance_attention") if owner else None
    return render(
        request,
        "jobs/dashboard.html",
        {
            "attention_data": attention_data,
            "finance_attention": finance_attention,
            "maintenance_attention": maintenance_attention,
            "settings_obj": settings_obj,
            "today": today,
            "jobs": day_jobs,
            "next_job": next_job,
            "used": used,
            "remaining": remaining,
            "capacity_percent": min(
                int((used / settings_obj.daily_job_limit) * 100)
                if settings_obj.daily_job_limit
                else 0,
                100,
            ),
            "attention": attention,
            "unscheduled": unscheduled,
            "completed_today": completed_today,
        },
    )


@staff_required
@require_GET
def job_list(request):
    form = JobFilterForm(request.GET or None)
    jobs = _visible_jobs(request.user)
    if form.is_valid():
        q = form.cleaned_data.get("q")
        date_filter = form.cleaned_data.get("date")
        status = form.cleaned_data.get("status")
        module = form.cleaned_data.get("module")
        priority = form.cleaned_data.get("priority")
        technician = form.cleaned_data.get("technician")
        if q:
            jobs = jobs.filter(
                Q(job_number__icontains=q)
                | Q(customer__name__icontains=q)
                | Q(customer__phone__icontains=q)
            )
        today = timezone.localdate()
        if date_filter == "today":
            start, end = _local_day_bounds(today)
            jobs = jobs.filter(scheduled_start__gte=start, scheduled_start__lt=end)
        elif date_filter == "week":
            start = today - timedelta(days=today.weekday())
            day_start, _ = _local_day_bounds(start)
            _, day_end = _local_day_bounds(start + timedelta(days=6))
            jobs = jobs.filter(scheduled_start__gte=day_start, scheduled_start__lt=day_end)
        elif date_filter == "month":
            first = today.replace(day=1)
            if first.month == 12:
                nxt = first.replace(year=first.year + 1, month=1)
            else:
                nxt = first.replace(month=first.month + 1)
            day_start, _ = _local_day_bounds(first)
            day_end, _ = _local_day_bounds(nxt - timedelta(days=1))
            jobs = jobs.filter(scheduled_start__gte=day_start, scheduled_start__lte=day_end)
        elif date_filter == "custom":
            if form.cleaned_data.get("date_from"):
                start, _ = _local_day_bounds(form.cleaned_data["date_from"])
                jobs = jobs.filter(scheduled_start__gte=start)
            if form.cleaned_data.get("date_to"):
                _, end = _local_day_bounds(form.cleaned_data["date_to"])
                jobs = jobs.filter(scheduled_start__lt=end)
        if status:
            jobs = jobs.filter(status=status)
        if module:
            jobs = jobs.filter(service_module=module)
        if priority:
            jobs = jobs.filter(priority=priority)
        if technician == "unassigned":
            jobs = jobs.filter(assigned_technician__isnull=True)
        elif technician:
            jobs = jobs.filter(assigned_technician_id=technician)
    paginator = Paginator(jobs.order_by("-scheduled_start", "-created_at"), 25)
    page = paginator.get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    context = {
        "form": form,
        "page_obj": page,
        "total": paginator.count,
        "querystring": query.urlencode(),
        "is_owner": is_owner(request.user),
    }
    if is_htmx(request):
        context["oob_counts"] = True
        return render(request, "jobs/_job_results.html", context)
    return render(request, "jobs/job_list.html", context)


@staff_required
@require_GET
def job_calendar(request):
    """Read-only week view of scheduled jobs for dispatch planning."""
    today = timezone.localdate()
    try:
        anchor = date.fromisoformat(request.GET.get("start", ""))
    except ValueError:
        anchor = today
    week_start = anchor - timedelta(days=anchor.weekday())
    week_end = week_start + timedelta(days=7)
    start_dt, _ = _local_day_bounds(week_start)
    end_dt, _ = _local_day_bounds(week_end)
    jobs = (
        _visible_jobs(request.user)
        .filter(scheduled_start__gte=start_dt, scheduled_start__lt=end_dt)
        .exclude(status__in=[Job.Status.CANCELLED, Job.Status.NO_SHOW])
        .order_by("scheduled_start")
    )
    jobs_by_day = {}
    for job in jobs:
        day = timezone.localtime(job.scheduled_start).date()
        jobs_by_day.setdefault(day, []).append(job)
    days = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        day_jobs = jobs_by_day.get(day, [])
        counted = sum(1 for job in day_jobs if job.status in Job.CAPACITY_STATUSES)
        days.append(
            {
                "date": day,
                "jobs": day_jobs,
                "count": counted,
                "is_today": day == today,
            }
        )
    settings_obj = BusinessSettings.get_solo()
    return render(
        request,
        "jobs/calendar.html",
        {
            "days": days,
            "week_start": week_start,
            "week_end_inclusive": week_end - timedelta(days=1),
            "prev_week": week_start - timedelta(days=7),
            "next_week": week_start + timedelta(days=7),
            "daily_job_limit": settings_obj.daily_job_limit,
            "is_owner": is_owner(request.user),
        },
    )


@owner_required
@require_http_methods(["GET", "POST"])
def job_create(request):
    settings_obj = BusinessSettings.get_solo()
    initial = {
        "estimated_duration_minutes": settings_obj.default_job_duration_minutes,
        "status": Job.Status.CONFIRMED,
        "source": Job.Source.PHONE,
        "priority": Job.Priority.NORMAL,
        "labor_charge": 0,
        "other_charge": 0,
        "discount_amount": 0,
    }
    quotation_param = (
        request.GET.get("quotation", "").strip()
        if request.method == "GET"
        else request.POST.get("quotation", "").strip()
    )
    source_quotation_id = int(quotation_param) if quotation_param.isdigit() else None
    if request.method == "GET" and source_quotation_id is not None:
        prefill = hooks.provide("quotation_prefill", quotation_id=source_quotation_id)
        if prefill:
            initial.update(
                {
                    "customer": prefill["customer_id"],
                    "problem_description": prefill["problem_description"],
                    "labor_charge": prefill["labor_charge"],
                    "discount_amount": prefill["discount_amount"],
                    "customer_visible_notes": prefill["customer_visible_notes"],
                    "internal_notes": prefill["internal_notes"],
                }
            )
    plan_param = (
        request.GET.get("maintenance_plan", "").strip()
        if request.method == "GET"
        else request.POST.get("maintenance_plan", "").strip()
    )
    source_plan_id = int(plan_param) if plan_param.isdigit() else None
    if request.method == "GET" and source_plan_id is not None and source_quotation_id is None:
        prefill = hooks.provide("maintenance_plan_prefill", plan_id=source_plan_id)
        if prefill:
            initial.update(
                {
                    "customer": prefill["customer_id"],
                    "problem_description": prefill["problem_description"],
                    "internal_notes": prefill["internal_notes"],
                }
            )
        else:
            source_plan_id = None
    form = JobForm(data=request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        cleaned = form.cleaned_data
        try:
            job = job_services.create_job(
                customer=cleaned["customer"],
                service_module=cleaned["service_module"],
                catalog_item=cleaned.get("catalog_item"),
                problem_description=cleaned["problem_description"],
                service_address=cleaned.get("service_address"),
                scheduled_start=cleaned.get("scheduled_start"),
                duration_minutes=cleaned["estimated_duration_minutes"],
                technician=cleaned.get("assigned_technician"),
                status=cleaned["status"],
                source=cleaned["source"],
                priority=cleaned["priority"],
                labor_charge=cleaned["labor_charge"],
                other_charge=cleaned["other_charge"],
                discount_amount=cleaned["discount_amount"],
                is_warranty=cleaned["is_warranty"],
                warranty_of_job=cleaned.get("warranty_of_job"),
                warranty_note=cleaned.get("warranty_note", ""),
                internal_notes=cleaned.get("internal_notes", ""),
                customer_visible_notes=cleaned.get("customer_visible_notes", ""),
                allow_override=cleaned["allow_override"],
                override_reason=cleaned.get("override_reason", ""),
                backdate_reason=cleaned.get("backdate_reason", ""),
                actor=request.user,
                request=request,
            )
        except SchedulingError as error:
            for violation in error.violations:
                form.add_error(None, violation.message)
        except WorkflowError as error:
            form.add_error(None, str(error))
        else:
            if source_quotation_id is not None:
                hooks.run(
                    "quotation_job_created",
                    quotation_id=source_quotation_id,
                    job=job,
                    actor=request.user,
                    request=request,
                )
            if source_plan_id is not None:
                hooks.run(
                    "maintenance_job_created",
                    plan_id=source_plan_id,
                    job=job,
                    actor=request.user,
                    request=request,
                )
            messages.success(request, _("Job %(number)s created.") % {"number": job.job_number})
            return redirect("jobs:detail", pk=job.pk)
    return render(
        request,
        "jobs/job_form.html",
        {
            "form": form,
            "title": _("New job"),
            "source_quotation_id": source_quotation_id,
            "source_maintenance_plan_id": source_plan_id,
        },
    )


@staff_required
@require_GET
def job_detail(request, pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    return render(request, "jobs/job_detail.html", _job_detail_context(request, job))


def _job_detail_context(request, job: Job, *, module_form=None, attachment_form=None):
    owner = is_owner(request.user)
    detail_form = JobDetailsForm(
        initial={
            "problem_description": job.problem_description,
            "diagnosis": job.diagnosis,
            "work_performed": job.work_performed,
            "internal_notes": job.internal_notes,
            "customer_visible_notes": job.customer_visible_notes,
            "priority": job.priority,
            "source": job.source,
            "labor_charge": job.labor_charge,
            "other_charge": job.other_charge,
            "discount_amount": job.discount_amount,
        }
    )
    if not owner:
        for field in ("labor_charge", "other_charge", "discount_amount"):
            detail_form.fields.pop(field, None)
    module_config, module_extension = service_registry.get_extension(job)
    if module_config is not None and module_form is None:
        module_form = module_config.form(instance=module_extension)
    return {
        "job": job,
        "is_owner": owner,
        "detail_form": detail_form,
        "status_form": StatusActionForm(),
        "part_form": PartForm(include_prices=owner),
        "task_form": TaskForm(),
        "history": job.history.select_related("changed_by").all(),
        "tasks": job.tasks.all(),
        "parts": job.parts.all(),
        "attachments": job.attachments.select_related("uploaded_by").all(),
        "attachment_form": attachment_form or JobAttachmentForm(),
        "late": job_is_late(job),
        "today": timezone.localdate(),
        "settings_obj": BusinessSettings.get_solo(),
        "module_config": module_config,
        "module_extension": module_extension,
        "module_form": module_form,
        "invoice": hooks.provide("job_invoice", job=job) if owner else None,
        "payment_status": hooks.provide("job_payment_status", job=job) if owner else None,
        "followup_suggestion": hooks.provide("job_followup_suggestion", job=job) if owner else None,
        "feedback": hooks.provide("job_feedback", job=job) if owner else None,
    }


def _detail_response(request, job: Job, *, module_form=None, attachment_form=None):
    """Render only the job-detail body for an htmx action."""
    return render(
        request,
        "jobs/_detail_response.html",
        _job_detail_context(request, job, module_form=module_form, attachment_form=attachment_form),
    )


def _checklist_response(request, job: Job, *, task_form=None):
    return render(
        request,
        "jobs/_checklist_response.html",
        {"job": job, "tasks": job.tasks.all(), "task_form": task_form or TaskForm()},
    )


def _parts_response(request, job: Job, *, part_form=None):
    return render(
        request,
        "jobs/_parts_response.html",
        {
            "job": job,
            "parts": job.parts.all(),
            "part_form": part_form or PartForm(include_prices=is_owner(request.user)),
            "is_owner": is_owner(request.user),
        },
    )


@staff_required
@require_POST
def job_module_details(request, pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    config, _extension, form = service_registry.bound_form(job, data=request.POST)
    if config is None:
        raise Http404("This service module has no detail form.")
    if form.is_valid():
        try:
            service_registry.save_extension(job, form, actor=request.user, request=request)
        except (
            service_registry.RegistryError,
            service_registry.ModuleMismatchError,
            WorkflowError,
        ) as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Module details saved."))
            if is_htmx(request):
                return _detail_response(request, job)
            return redirect("jobs:detail", pk=job.pk)
    if is_htmx(request):
        return _detail_response(request, job, module_form=form)
    return render(
        request,
        "jobs/job_detail.html",
        _job_detail_context(request, job, module_form=form),
    )


@staff_required
@require_http_methods(["GET", "POST"])
def job_edit(request, pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    owner = is_owner(request.user)
    form = JobDetailsForm(
        data=request.POST or None,
        initial={
            "problem_description": job.problem_description,
            "diagnosis": job.diagnosis,
            "work_performed": job.work_performed,
            "internal_notes": job.internal_notes,
            "customer_visible_notes": job.customer_visible_notes,
            "priority": job.priority,
            "source": job.source,
            "labor_charge": job.labor_charge,
            "other_charge": job.other_charge,
            "discount_amount": job.discount_amount,
        },
    )
    if not owner:
        for field in ("labor_charge", "other_charge", "discount_amount"):
            form.fields.pop(field, None)
    if request.method == "POST" and form.is_valid():
        data = {
            key: value
            for key, value in form.cleaned_data.items()
            if key != "reason" and value is not None
        }
        try:
            job_services.update_job_details(
                job,
                actor=request.user,
                reason=form.cleaned_data.get("reason", ""),
                request=request,
                **data,
            )
        except WorkflowError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Job record updated."))
            return redirect("jobs:detail", pk=job.pk)
    return render(
        request,
        "jobs/job_edit.html",
        {"form": form, "job": job, "title": _("Edit job record")},
    )


@owner_required
@require_http_methods(["GET", "POST"])
def job_reschedule(request, pk: int):
    job = get_object_or_404(Job, pk=pk)
    form = RescheduleForm(
        data=request.POST or None,
        initial={
            "scheduled_start": job.scheduled_start,
            "estimated_duration_minutes": job.estimated_duration_minutes,
            "assigned_technician": job.assigned_technician,
        },
    )
    if request.method == "POST" and form.is_valid():
        cleaned = form.cleaned_data
        try:
            job_services.reschedule_job(
                job,
                actor=request.user,
                scheduled_start=cleaned["scheduled_start"],
                duration_minutes=cleaned["estimated_duration_minutes"],
                technician=cleaned.get("assigned_technician"),
                reason=cleaned["reason"],
                allow_override=cleaned["allow_override"],
                override_reason=cleaned.get("override_reason", ""),
                backdate_reason=cleaned.get("backdate_reason", ""),
                request=request,
            )
        except SchedulingError as error:
            for violation in error.violations:
                form.add_error(None, violation.message)
        except WorkflowError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _("Job rescheduled."))
            return redirect("jobs:detail", pk=job.pk)
    return render(
        request,
        "jobs/job_reschedule.html",
        {"form": form, "job": job, "title": _("Reschedule job")},
    )


@staff_required
@require_POST
def job_status_action(request, pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    action = request.POST.get("action", "")
    form = StatusActionForm(data=request.POST)
    if not form.is_valid():
        messages.error(request, _("Check the entered values and try again."))
        if is_htmx(request):
            return _detail_response(request, job)
        return redirect("jobs:detail", pk=job.pk)
    try:
        transition_job(
            job,
            action,
            actor=request.user,
            reason=form.cleaned_data.get("reason", ""),
            delay_reason=form.cleaned_data.get("delay_reason", ""),
            correction_reason=form.cleaned_data.get("correction_reason", ""),
            work_performed=form.cleaned_data.get("work_performed") or None,
            request=request,
        )
    except WorkflowError as error:
        messages.error(request, str(error))
    except SchedulingError as error:
        messages.error(request, " ".join(v.message for v in error.violations))
    else:
        messages.success(
            request, _("Job status updated to %(status)s.") % {"status": job.get_status_display()}
        )
    if is_htmx(request):
        return _detail_response(request, job)
    return redirect("jobs:detail", pk=job.pk)


@staff_required
@require_POST
def job_attachment_add(request, pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    form = JobAttachmentForm(request.POST, request.FILES)
    attachment_form = form
    if form.is_valid():
        try:
            add_attachment(
                job,
                uploaded_file=form.cleaned_data["file"],
                kind=form.cleaned_data["kind"],
                notes=form.cleaned_data.get("notes", ""),
                actor=request.user,
                request=request,
            )
        except WorkflowError as error:
            form.add_error("file", str(error))
            messages.error(request, str(error))
        else:
            messages.success(request, _("Attachment uploaded."))
            if is_htmx(request):
                return _detail_response(request, job)
            return redirect("jobs:detail", pk=job.pk)
    else:
        messages.error(request, _("Could not upload the attachment. Check the file."))
    if is_htmx(request):
        return _detail_response(request, job, attachment_form=attachment_form)
    return render(
        request,
        "jobs/job_detail.html",
        _job_detail_context(request, job, attachment_form=attachment_form),
    )


@staff_required
@require_GET
def job_attachment_download(request, pk: int, attachment_pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    attachment = get_object_or_404(JobAttachment, pk=attachment_pk, job=job)
    if not attachment.file or not attachment.file.storage.exists(attachment.file.name):
        raise Http404(_("Attachment file is missing."))
    content_type = EXTENSION_TYPES.get(
        Path(attachment.file.name).suffix.lower(), "application/octet-stream"
    )
    is_image = content_type.startswith("image/")
    response = FileResponse(
        attachment.file.open("rb"),
        content_type=content_type,
        as_attachment=not is_image,
        filename=attachment.original_filename or Path(attachment.file.name).name,
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@staff_required
@require_POST
def job_part_add(request, pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    form = PartForm(data=request.POST, include_prices=is_owner(request.user))
    part_form = form
    if form.is_valid():
        try:
            part = job_services.add_part(
                job, actor=request.user, request=request, **form.cleaned_data
            )
        except WorkflowError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, _("Part recorded: %(name)s") % {"name": part.part_name})
            part_form = None
    else:
        messages.error(request, _("Could not add the part. Check the values."))
    if is_htmx(request):
        return _parts_response(request, job, part_form=part_form)
    return redirect("jobs:detail", pk=job.pk)


@staff_required
@require_POST
def job_task_add(request, pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    form = TaskForm(data=request.POST)
    task_form = form
    if form.is_valid():
        job_services.add_task(
            job,
            actor=request.user,
            label=form.cleaned_data["label"],
            notes=form.cleaned_data.get("notes", ""),
            request=request,
        )
        task_form = None
    else:
        messages.error(request, _("Could not add the checklist item."))
    if is_htmx(request):
        return _checklist_response(request, job, task_form=task_form)
    return redirect("jobs:detail", pk=job.pk)


@staff_required
@require_POST
def job_task_toggle(request, pk: int, task_pk: int):
    job = get_object_or_404(_visible_jobs(request.user), pk=pk)
    task = get_object_or_404(JobTask, pk=task_pk, job=job)
    job_services.toggle_task(task, actor=request.user, request=request)
    if is_htmx(request):
        return _checklist_response(request, job)
    return redirect("jobs:detail", pk=job.pk)


@owner_required
@require_GET
def customer_history(request, customer_pk: int):
    customer = get_object_or_404(Customer, pk=customer_pk)
    jobs = customer.jobs.select_related("service_module", "assigned_technician").order_by(
        "-created_at"
    )
    paginator = Paginator(jobs, 25)
    page = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "jobs/customer_history.html",
        {"customer": customer, "page_obj": page},
    )
