from django.db import migrations

MODULES = [
    ("electrical", "Electrical", 1),
    ("refrigerator", "Refrigerator", 2),
    ("ac", "Air Conditioning", 3),
    ("plumbing", "Plumbing", 4),
]


def seed_modules(apps, schema_editor):
    ServiceModule = apps.get_model("catalog", "ServiceModule")
    for code, name, order in MODULES:
        ServiceModule.objects.update_or_create(
            code=code,
            defaults={"name": name, "sort_order": order, "is_enabled": True},
        )


def unseed_modules(apps, schema_editor):
    ServiceModule = apps.get_model("catalog", "ServiceModule")
    ServiceModule.objects.filter(code__in=[code for code, _name, _order in MODULES]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_modules, unseed_modules),
    ]
