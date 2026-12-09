from __future__ import annotations

from django.contrib import admin

from .models import ACJobInfo


@admin.register(ACJobInfo)
class ACJobInfoAdmin(admin.ModelAdmin):
    list_display = ("job", "unit_type", "tonnage", "gas_type", "cleaning_done")
    search_fields = ("job__job_number", "job__customer__name")
