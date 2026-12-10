"""Tiny in-process hook registry (ARCHITECTURE.md §7).

Hooks are explicit, idempotent service calls used for cross-app orchestration
such as "job completed → create draft invoice". They must never replace calls
inside one app, and failures must not break the caller's transaction.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable

from django.db import transaction

logger = logging.getLogger(__name__)

_HOOKS: dict[str, list[Callable]] = defaultdict(list)


def register(name: str, func: Callable) -> None:
    if func not in _HOOKS[name]:
        _HOOKS[name].append(func)


def clear() -> None:
    """Test helper: drop all registered hooks."""
    _HOOKS.clear()


def run(name: str, **kwargs) -> list[Exception]:
    """Run every hook in its own savepoint; return failures for logging/tests."""
    failures: list[Exception] = []
    for func in list(_HOOKS.get(name, [])):
        try:
            with transaction.atomic():
                func(**kwargs)
        except Exception as error:  # noqa: BLE001 - hooks must not break callers
            failures.append(error)
            logger.exception("Hook %s failed in %s", name, func)
    return failures


def provide(name: str, **kwargs):
    """Return the first non-None value from provider hooks (read-only helpers)."""
    for func in list(_HOOKS.get(name, [])):
        try:
            value = func(**kwargs)
        except Exception:  # noqa: BLE001 - providers must not break pages
            logger.exception("Provider %s failed in %s", name, func)
            continue
        if value is not None:
            return value
    return None
