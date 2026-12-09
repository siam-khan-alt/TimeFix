"""Seed example catalog items for Phase 3 (owner reviews names/durations).

Examples only: labor charge stays 0 and warranty stays blank so the owner sets
real prices and warranty promises. Existing items with the same name are left
untouched (the owner may already have edited them).
"""

from django.db import migrations

EXAMPLES = {
    "electrical": [
        ("Fault diagnosis / inspection", 60),
        ("Switch/socket replacement (per point)", 60),
        ("Light/fan installation", 90),
        ("Wiring work (per point/run)", 120),
        ("Circuit breaker replacement", 90),
        ("Earthing/safety check", 60),
    ],
    "refrigerator": [
        ("Diagnosis / inspection", 60),
        ("Gas refill / leak repair", 120),
        ("Compressor/relay/thermostat replacement", 120),
        ("General service/cleaning", 90),
    ],
    "ac": [
        ("AC service/cleaning (per unit)", 90),
        ("Installation (split)", 180),
        ("Gas charging / leak repair", 120),
        ("Diagnosis/repair", 60),
    ],
    "plumbing": [
        ("Leak diagnosis/repair", 60),
        ("Blockage clearing", 90),
        ("Tap/valve/fitting replacement", 60),
        ("Water-line installation (per run)", 180),
    ],
}


def seed_catalog(apps, schema_editor):
    ServiceModule = apps.get_model("catalog", "ServiceModule")
    ServiceCatalogItem = apps.get_model("catalog", "ServiceCatalogItem")
    for module_code, items in EXAMPLES.items():
        module = ServiceModule.objects.filter(code=module_code).first()
        if module is None:
            continue
        for name, duration in items:
            ServiceCatalogItem.objects.get_or_create(
                module=module,
                name=name,
                defaults={
                    "default_duration_minutes": duration,
                    "default_labor_charge": 0,
                    "default_warranty_days": None,
                    "is_active": True,
                },
            )


def unseed_catalog(apps, schema_editor):
    ServiceModule = apps.get_model("catalog", "ServiceModule")
    ServiceCatalogItem = apps.get_model("catalog", "ServiceCatalogItem")
    for module_code, items in EXAMPLES.items():
        module = ServiceModule.objects.filter(code=module_code).first()
        if module is None:
            continue
        names = [name for name, _duration in items]
        ServiceCatalogItem.objects.filter(module=module, name__in=names).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0002_seed_modules"),
    ]

    operations = [
        migrations.RunPython(seed_catalog, unseed_catalog),
    ]
