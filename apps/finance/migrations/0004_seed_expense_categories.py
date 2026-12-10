"""Seed the canonical expense categories (FINANCE.md §8, DATABASE.md §8.6).

Owners may rename/disable these; rows are only created when missing.
"""

from django.db import migrations

CATEGORIES = [
    ("Transport", 10),
    ("Parts & Materials", 20),
    ("Employee Payment", 30),
    ("Rent", 40),
    ("Utilities", 50),
    ("Tools & Equipment", 60),
    ("Marketing", 70),
    ("Other", 80),
]


def seed_categories(apps, schema_editor):
    ExpenseCategory = apps.get_model("finance", "ExpenseCategory")
    for name, sort_order in CATEGORIES:
        ExpenseCategory.objects.get_or_create(
            name=name,
            defaults={"sort_order": sort_order, "is_active": True},
        )


def unseed_categories(apps, schema_editor):
    ExpenseCategory = apps.get_model("finance", "ExpenseCategory")
    ExpenseCategory.objects.filter(name__in=[name for name, _ in CATEGORIES]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0003_expensecategory_expense"),
    ]

    operations = [
        migrations.RunPython(seed_categories, unseed_categories),
    ]
