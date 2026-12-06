"""The newest release is found by version number, never by comparing tags as text."""

from bumpkit import latest_release


def test_one_tag_is_its_own_latest_release():
    assert latest_release(["v1.0.0"]) == "v1.0.0"


def test_minor_numbers_compare_as_numbers():
    assert latest_release(["v1.9.0", "v1.10.0", "v1.2.0"]) == "v1.10.0"


def test_a_tag_without_the_v_prefix_counts_the_same(history):
    assert latest_release([*history, "1.12.0"]) == "1.12.0"
