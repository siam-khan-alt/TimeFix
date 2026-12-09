"""Append-only audit logging helper (SECURITY.md §7)."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from apps.core.models import AuditLog


def client_ip(request: HttpRequest | None) -> str | None:
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def record_audit(
    *,
    action: str,
    entity_type: str,
    entity_id: str | int = "",
    actor=None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str = "",
    request: HttpRequest | None = None,
) -> AuditLog:
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else "",
        before=before,
        after=after,
        reason=reason,
        ip_address=client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:255] if request else ""),
    )


def snapshot(instance, fields: list[str]) -> dict[str, Any]:
    """Build a JSON-safe before/after snapshot for audited fields."""
    data: dict[str, Any] = {}
    for field in fields:
        value = getattr(instance, field, None)
        if hasattr(value, "isoformat"):
            value = value.isoformat()
        if value is not None and not isinstance(value, (str, int, float, bool, list, dict)):
            value = str(value)
        data[field] = value
    return data
