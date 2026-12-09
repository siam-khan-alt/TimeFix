from __future__ import annotations

from django.contrib import admin

from .models import Quotation, QuotationLine


class QuotationLineInline(admin.TabularInline):
    model = QuotationLine
    extra = 1


@admin.register(Quotation)
class QuotationAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "customer",
        "status",
        "issue_date",
        "valid_until",
        "total_amount",
    )
    list_filter = ("status", "issue_date")
    search_fields = ("number", "customer__name", "customer__phone")
    readonly_fields = ("number", "subtotal", "total_amount", "created_at", "updated_at")
    inlines = [QuotationLineInline]
