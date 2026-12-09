from django.contrib import admin

from .models import ServiceCatalogItem, ServiceModule


@admin.register(ServiceModule)
class ServiceModuleAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "is_enabled", "sort_order")
    list_filter = ("is_enabled",)
    readonly_fields = ("code",)


@admin.register(ServiceCatalogItem)
class ServiceCatalogItemAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "module",
        "default_duration_minutes",
        "default_labor_charge",
        "is_active",
    )
    list_filter = ("module", "is_active")
    search_fields = ("name",)
