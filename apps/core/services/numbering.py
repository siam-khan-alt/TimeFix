"""Transactional document numbering (DATABASE.md §11.2)."""

from __future__ import annotations

from datetime import date

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import DocumentSequence


def next_number(
    scope: str,
    *,
    prefix: str,
    width: int = 4,
    annual: bool = False,
    on_date: date | None = None,
) -> str:
    """Return the next unique number for ``scope``.

    Continuous scopes (customer, employee) use ``period_year = 0`` and numbers
    like ``CUS-00001``. Annual scopes (job, invoice...) include the local year.
    Numbers are never reused; a rollback does not consume a number.
    """
    year = (on_date or timezone.localdate()).year if annual else 0
    for attempt in range(3):
        try:
            with transaction.atomic():
                DocumentSequence.objects.get_or_create(scope=scope, period_year=year)
                sequence = DocumentSequence.objects.select_for_update().get(
                    scope=scope, period_year=year
                )
                sequence.last_number += 1
                sequence.save(update_fields=["last_number"])
                number = sequence.last_number
            break
        except IntegrityError:
            if attempt == 2:
                raise
            continue
    if annual:
        return f"{prefix}-{year}-{number:0{width}d}"
    return f"{prefix}-{number:0{width}d}"
