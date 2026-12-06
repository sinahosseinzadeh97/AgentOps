"""The heading a release gets in CHANGELOG.md."""

import datetime

from .releases import parse


def heading(tag: str, day: datetime.date) -> str:
    """'## 1.4.0 - 2026-03-20' for tag v1.4.0, as Keep a Changelog writes it."""
    return f"## {parse(tag)} - {day.isoformat()}"
