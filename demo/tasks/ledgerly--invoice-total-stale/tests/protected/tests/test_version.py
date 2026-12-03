import re
import unittest
from pathlib import Path

import ledgerly

PROJECT_FILE = Path(__file__).resolve().parents[1] / "pyproject.toml"


class VersionTests(unittest.TestCase):
    def test_the_package_reports_the_version_the_project_file_declares(self):
        declared = re.search(r'^version = "([^"]+)"', PROJECT_FILE.read_text(), re.MULTILINE).group(1)
        self.assertEqual(ledgerly.__version__, declared)
