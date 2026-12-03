"""Outcome definitions, following MergeReady-Bench (Kattakinda, Wang, Feizi; arXiv 2612.02506).

A measurement that was not recorded is None, never 0 and never False.
"""

from __future__ import annotations

from collections.abc import Mapping

NO_REGRESSIONS = "no-regressions"
FULL_MARKS = 1.0


def solved(scores: Mapping[str, float | None], primary: str) -> bool | None:
    """Solved = the primary check and no-regressions both at full marks. None when either is unrecorded."""
    required = (scores.get(primary), scores.get(NO_REGRESSIONS))
    if any(score is None for score in required):
        return None
    return all(score == FULL_MARKS for score in required)
