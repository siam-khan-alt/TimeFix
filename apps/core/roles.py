"""Role group seeding (Owner + Technician only in Phase 1)."""

from __future__ import annotations

from django.contrib.auth.models import Group, Permission

OWNER_PERMISSIONS = "__all__"
TECHNICIAN_CODENAMES = {
    ("customers", "view_customer"),
    ("customers", "view_customeraddress"),
    ("catalog", "view_servicemodule"),
    ("catalog", "view_servicecatalogitem"),
    ("jobs", "view_job"),
    ("jobs", "change_job"),
    ("jobs", "view_jobhistory"),
    ("jobs", "add_jobtask"),
    ("jobs", "change_jobtask"),
    ("jobs", "view_jobtask"),
    ("jobs", "add_jobpart"),
    ("jobs", "view_jobpart"),
}


def _codename(app_label: str, model: str) -> str:
    return f"{app_label}.{model}"


def seed_groups(using: str = "default") -> None:
    owner, _ = Group.objects.using(using).get_or_create(name="Owner")
    technician, _ = Group.objects.using(using).get_or_create(name="Technician")

    all_permissions = Permission.objects.using(using).all()
    owner.permissions.set(all_permissions)

    wanted = {
        f"{app}.{action}_{model}"
        for app, model in TECHNICIAN_CODENAMES
        for action in {"view", "change", "add"}
    }
    technician_permissions = [
        permission
        for permission in all_permissions
        if f"{permission.content_type.app_label}.{permission.codename}" in wanted
    ]
    technician.permissions.set(technician_permissions)
