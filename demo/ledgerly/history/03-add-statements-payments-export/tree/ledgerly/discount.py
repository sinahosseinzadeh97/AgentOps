"""Percentage discounts."""

from decimal import Decimal

from .money import round_cents, to_money

HUNDRED = Decimal("100")


def apply_discount(amount, percent) -> Decimal:
    """The amount after taking `percent` off, rounded to cents. `percent` is from 0 to 100."""
    return round_cents(to_money(amount) * (HUNDRED - to_money(percent)) / HUNDRED)
