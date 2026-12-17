from django.contrib import admin

from .models import Job, JobAttachment, JobHistory, JobPart, JobTask


class JobPartInline(admin.TabularInline):
    model = JobPart
    extra = 0


class JobTaskInline(admin.TabularInline):
    model = JobTask
    extra = 0


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = (
        "job_number",
        "customer",
        "service_module",
        "status",
        "scheduled_start",
        "assigned_technician",
    )
    list_filter = ("status", "service_module", "is_warranty")
    search_fields = ("job_number", "customer__name", "customer__phone")
    readonly_fields = ("job_number", "created_at", "updated_at")
    inlines = [JobTaskInline, JobPartInline]


@admin.register(JobHistory)
class JobHistoryAdmin(admin.ModelAdmin):
    list_display = ("job", "event_type", "from_status", "to_status", "changed_at")
    list_filter = ("event_type",)
    readonly_fields = [field.name for field in JobHistory._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(JobTask)
class JobTaskAdmin(admin.ModelAdmin):
    list_display = ("job", "label", "is_done", "sort_order")
    search_fields = ("label", "job__job_number")


@admin.register(JobPart)
class JobPartAdmin(admin.ModelAdmin):
    list_display = ("job", "part_name", "quantity", "purchaser")
    list_filter = ("purchaser",)
    search_fields = ("part_name", "job__job_number")


@admin.register(JobAttachment)
class JobAttachmentAdmin(admin.ModelAdmin):
    list_display = ("job", "kind", "original_filename", "uploaded_by", "created_at")
    list_filter = ("kind",)
    readonly_fields = [field.name for field in JobAttachment._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
