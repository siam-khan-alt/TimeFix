"""Authentication helpers: login throttling and role/group consistency."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from apps.core.models import AuditLog, User
from apps.core.services.audit import record_audit

LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW_MINUTES = 15


def failed_login_count(phone: str) -> int:
    since = timezone.now() - timedelta(minutes=LOGIN_FAILURE_WINDOW_MINUTES)
    return AuditLog.objects.filter(
        action=AuditLog.Action.LOGIN_FAILED,
        entity_id=phone,
        created_at__gte=since,
    ).count()


def is_login_blocked(phone: str) -> bool:
    return failed_login_count(phone) >= LOGIN_FAILURE_LIMIT


def record_login_failure(phone: str, request=None) -> None:
    record_audit(
        action=AuditLog.Action.LOGIN_FAILED,
        entity_type="core.User",
        entity_id=phone,
        reason="Failed login attempt",
        request=request,
    )


def role_group_name(role: str) -> str | None:
    if role == User.Role.OWNER:
        return "Owner"
    if role == User.Role.TECHNICIAN:
        return "Technician"
    return None


def ensure_role_group(user: User) -> None:
    """Keep the coarse role and Django group membership consistent."""
    from django.contrib.auth.models import Group

    group_name = role_group_name(user.role)
    user.groups.clear()
    if group_name:
        group, _created = Group.objects.get_or_create(name=group_name)
        user.groups.add(group)
