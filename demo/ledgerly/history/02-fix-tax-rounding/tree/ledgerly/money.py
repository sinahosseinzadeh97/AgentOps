"""Money arithmetic.

Every amount is a decimal.Decimal. Floats are refused at the boundary because
binary floating point cannot represent most cent values exactly.
"""

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def to_money(value) -> Decimal:
    """Convert a str, int or Decimal to Decimal. Floats and bools are refused."""
    if isinstance(value, (float, bool)):
        raise TypeError("amounts must be str, int or Decimal, not " + type(value).__name__)
    return Decimal(value)


def round_cents(amount) -> Decimal:
    """Round an amount to whole cents; a half cent rounds away from zero."""
    return to_money(amount).quantize(CENT, rounding=ROUND_HALF_UP)
