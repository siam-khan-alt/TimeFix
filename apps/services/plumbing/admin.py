from __future__ import annotations

from django.contrib import admin

from .models import PlumbingJobInfo


@admin.register(PlumbingJobInfo)
class PlumbingJobInfoAdmin(admin.ModelAdmin):
    list_display = ("job", "issue_type", "pipe_material", "leak_location")
    search_fields = ("job__job_number", "job__customer__name", "leak_location")
