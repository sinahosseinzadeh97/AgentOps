"""The import rules from AGENTS.md, checked on the source so a wrong import cannot hide."""

import ast
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "ledgerly"
# module -> the package modules it may import
ALLOWED = {
    "money": set(),
    "invoice": {"money"},
    "discount": {"money"},
    "payments": {"money"},
    "ledger": {"money", "invoice"},
    "statement": {"money", "ledger"},
    "export": {"money", "ledger"},
}


def package_imports(path):
    """The ledgerly modules a source file imports, at any depth in the file."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            found.update([node.module.split(".")[0]] if node.module else [alias.name for alias in node.names])
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "ledgerly":
            parts = node.module.split(".")
            found.update([parts[1]] if len(parts) > 1 else [alias.name for alias in node.names])
        elif isinstance(node, ast.Import):
            found.update(alias.name.split(".")[1] for alias in node.names if alias.name.startswith("ledgerly."))
    return found


class LayeringTests(unittest.TestCase):
    def test_every_module_imports_only_from_the_layers_below_it(self):
        for name, allowed in ALLOWED.items():
            with self.subTest(module=name):
                self.assertLessEqual(package_imports(PACKAGE / (name + ".py")), allowed)
