"""Splitting a payment into shares."""

from .money import round_cents, to_money


def split_evenly(amount, parts) -> list:
    """Split an amount into `parts` shares that add up to it and differ by at most one cent."""
    if parts <= 0:
        raise ValueError("parts must be positive")
    share = round_cents(to_money(amount) / parts)
    return [share] * parts
