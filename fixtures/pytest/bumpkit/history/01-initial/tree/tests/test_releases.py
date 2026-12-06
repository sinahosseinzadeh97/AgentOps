"""Release bookkeeping as it works today."""

import pytest

from bumpkit import latest_release, next_version


def test_the_latest_release_skips_pre_releases(history):
    assert latest_release(history) == "v1.1.0"


def test_there_is_no_latest_release_without_a_final_one():
    with pytest.raises(ValueError):
        latest_release(["v1.0.0-rc.1"])


@pytest.mark.parametrize(
    ("changes", "expected"),
    [(["fix"], "1.4.3"), (["feature"], "1.5.0"), (["fix", "breaking"], "2.0.0")],
)
def test_the_largest_change_decides_the_next_version(changes, expected):
    assert next_version("1.4.2", changes) == expected


def test_an_unknown_kind_of_change_is_refused():
    with pytest.raises(ValueError, match="unknown"):
        next_version("1.4.2", ["refactor"])
