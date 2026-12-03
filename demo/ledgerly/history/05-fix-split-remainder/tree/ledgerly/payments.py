"""Splitting a payment into shares."""

from .money import CENT, round_cents


def split_evenly(amount, parts) -> list:
    """Split an amount into `parts` shares that add up to it and differ by at most one cent.

    The first shares take the cents that do not divide evenly.
    """
    if parts <= 0:
        raise ValueError("parts must be positive")
    cents = int(round_cents(amount) / CENT)
    share, extra = divmod(cents, parts)
    return [(share + (1 if position < extra else 0)) * CENT for position in range(parts)]
