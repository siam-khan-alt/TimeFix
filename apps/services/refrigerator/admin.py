from __future__ import annotations

from django.contrib import admin

from .models import RefrigerationJobInfo


@admin.register(RefrigerationJobInfo)
class RefrigerationJobInfoAdmin(admin.ModelAdmin):
    list_display = ("job", "appliance_type", "brand", "model", "gas_type")
    search_fields = ("job__job_number", "job__customer__name", "brand", "model")
