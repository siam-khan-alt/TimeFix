from django.contrib import admin

from .models import Customer, CustomerAddress


class CustomerAddressInline(admin.TabularInline):
    model = CustomerAddress
    extra = 0


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "phone", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name", "phone", "alt_phone")
    readonly_fields = ("code", "archived_at", "created_at", "updated_at")
    inlines = [CustomerAddressInline]


@admin.register(CustomerAddress)
class CustomerAddressAdmin(admin.ModelAdmin):
    list_display = ("customer", "label", "area", "is_primary", "is_active")
    list_filter = ("is_primary", "is_active")
    search_fields = ("customer__name", "area", "address_line")
