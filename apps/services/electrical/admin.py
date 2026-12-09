from __future__ import annotations

from django.contrib import admin

from .models import ElectricalJobInfo


@admin.register(ElectricalJobInfo)
class ElectricalJobInfoAdmin(admin.ModelAdmin):
    list_display = ("job", "wiring_type", "circuit_points", "safety_checks_done")
    search_fields = ("job__job_number", "job__customer__name")
    readonly_fields = ()
