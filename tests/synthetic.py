"""Synthetic outcome matrices for the statistics tests. They are drawn, not measured, and describe no agent."""

import numpy as np

from agenteval import stats

Outcomes = tuple[np.ndarray, np.ndarray]


def outcomes(tasks: int, attempts: int, rate_a: float, rate_b: float, seed: int = 4) -> Outcomes:
    """Two agents' attempts on the same tasks, one boolean row per task.

    Each task has its own difficulty, the same for both agents, so their results rise and fall together
    from task to task as real ones do.
    """
    rng = np.random.default_rng(seed)
    difficulty = rng.uniform(-0.3, 0.3, size=(tasks, 1))
    a, b = (rng.random((tasks, attempts)) < np.clip(rate + difficulty, 0, 1) for rate in (rate_a, rate_b))
    return a, b


def tables(a: np.ndarray, b: np.ndarray) -> list[stats.Table]:
    """One stratum per task: A's met and unmet attempts, then B's."""
    return [(int(x.sum()), int((~x).sum()), int(y.sum()), int((~y).sum())) for x, y in zip(a, b, strict=True)]


def differences(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """A's rate minus B's on each task."""
    return a.mean(axis=1) - b.mean(axis=1)
