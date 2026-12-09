"""Server-side role checks. Hiding UI is never authorization (BR-704)."""

from __future__ import annotations

from functools import wraps

from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

OWNER_GROUP = "Owner"
TECHNICIAN_GROUP = "Technician"


def is_owner(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and (user.is_superuser or getattr(user, "role", None) == "owner")
    )


def is_technician(user) -> bool:
    return bool(user and user.is_authenticated and getattr(user, "role", None) == "technician")


def owner_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if not is_owner(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


def staff_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if not (is_owner(request.user) or is_technician(request.user)):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper
