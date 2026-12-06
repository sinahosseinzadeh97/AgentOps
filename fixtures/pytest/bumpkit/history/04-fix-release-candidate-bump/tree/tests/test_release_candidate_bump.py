"""A pre-release is released as its own version when that version already carries the change."""

import pytest

from bumpkit import next_version


@pytest.mark.parametrize(
    ("current", "changes", "expected"),
    [
        ("2.0.0-rc.1", ["fix"], "2.0.0"),
        ("1.5.0-rc.2", ["feature", "fix"], "1.5.0"),
        ("3.0.0-beta.4", ["breaking"], "3.0.0"),
        ("1.4.2-rc.1", ["feature"], "1.5.0"),
        ("1.5.0-rc.1", ["breaking"], "2.0.0"),
        ("1.4.2", ["fix"], "1.4.3"),
    ],
)
def test_the_next_version_of_a_pre_release(current, changes, expected):
    assert next_version(current, changes) == expected
