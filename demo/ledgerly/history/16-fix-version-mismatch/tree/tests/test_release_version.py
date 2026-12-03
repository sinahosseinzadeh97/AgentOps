import re
import unittest
from pathlib import Path

import ledgerly

PROJECT_FILE = Path(__file__).resolve().parents[1] / "pyproject.toml"


class ReleaseVersionTests(unittest.TestCase):
    def test_the_package_reports_the_released_version(self):
        self.assertEqual(ledgerly.__version__, "0.4.0")

    def test_the_project_file_still_declares_the_released_version(self):
        declared = re.search(r'^version = "([^"]+)"', PROJECT_FILE.read_text(), re.MULTILINE).group(1)
        self.assertEqual(declared, "0.4.0")
