from django.db import migrations

TECHNICIAN_CODENAMES = {
    "customers.view_customer",
    "customers.view_customeraddress",
    "catalog.view_servicemodule",
    "catalog.view_servicecatalogitem",
    "jobs.view_job",
    "jobs.change_job",
    "jobs.view_jobhistory",
    "jobs.add_jobtask",
    "jobs.change_jobtask",
    "jobs.view_jobtask",
    "jobs.add_jobpart",
    "jobs.view_jobpart",
}


def seed_settings_and_groups(apps, schema_editor):
    BusinessSettings = apps.get_model("core", "BusinessSettings")
    BusinessSettings.objects.get_or_create(pk=1)

    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")

    owner, _ = Group.objects.get_or_create(name="Owner")
    owner.permissions.set(Permission.objects.all())

    technician, _ = Group.objects.get_or_create(name="Technician")
    wanted = []
    for permission in Permission.objects.select_related("content_type"):
        key = f"{permission.content_type.app_label}.{permission.codename}"
        if key in TECHNICIAN_CODENAMES:
            wanted.append(permission)
    technician.permissions.set(wanted)


def unseed_settings_and_groups(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.filter(name__in=["Owner", "Technician"]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0002_documentsequence_employee_auditlog_businesssettings"),
        ("customers", "0001_initial"),
        ("catalog", "0001_initial"),
        ("jobs", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_settings_and_groups, unseed_settings_and_groups),
    ]
