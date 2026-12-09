from __future__ import annotations

from django.conf import settings

from apps.core.permissions import is_owner


def shell(request):
    user = getattr(request, "user", None)
    return {
        "is_owner_user": bool(user and user.is_authenticated and is_owner(user)),
        "app_version": settings.APP_VERSION,
    }
