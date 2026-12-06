"""Shared test data."""

import pytest

from bumpkit.releases import parse


@pytest.fixture
def history() -> list[str]:
    """A release history as `git tag --sort=creatordate` lists it: oldest first."""
    return sorted(["v1.1.0", "v0.9.0", "v1.0.0", "v1.0.0-rc.1"], key=parse)
