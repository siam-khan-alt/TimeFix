from decimal import ROUND_HALF_UP, Decimal

MONEY_QUANT = Decimal("0.01")


def money(value) -> Decimal:
    """Quantize a money value to 2dp with ROUND_HALF_UP (FINANCE.md §4)."""
    return Decimal(value or 0).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
