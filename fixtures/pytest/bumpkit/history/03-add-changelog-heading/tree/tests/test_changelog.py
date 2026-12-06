"""Changelog headings."""

import datetime

from bumpkit.changelog import heading


def test_a_heading_names_the_version_without_its_v_and_the_day():
    assert heading("v1.4.0", datetime.date(2026, 3, 20)) == "## 1.4.0 - 2026-03-20"


def test_a_pre_release_keeps_its_label():
    assert heading("2.0.0-rc.1", datetime.date(2026, 4, 1)) == "## 2.0.0-rc.1 - 2026-04-01"
