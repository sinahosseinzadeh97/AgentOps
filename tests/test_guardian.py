"""The Architecture Guardian: policies are strict and versioned, rules read source without running it,
and only what the attempt added or changed is reported."""

import importlib.util
import textwrap
import tomllib
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from agenteval.cli import main as aes
from agenteval.config import REPO_ROOT
from agenteval.db import session_scope
from agenteval.guardian import (
    Change,
    GuardianError,
    PolicyError,
    add_policy,
    changes_from_diff,
    evaluate,
    load_policy,
    matches,
    policies_for,
    read_policy,
)

DEMO_POLICY = REPO_ROOT / "demo/policies/ledgerly.toml"
LAYERING_TASK = REPO_ROOT / "demo/tasks/ledgerly--other-invoice-part-paid"
RULE = {"id": "r", "kind": "forbidden-import", "modules": ["os"]}


def _policy(*rules: dict[str, Any]) -> Any:
    return load_policy({"name": "test-policy", "repo": "ledgerly", "rules": list(rules)})


def _source(code: str) -> bytes:
    return textwrap.dedent(code).lstrip("\n").encode()


def _found(
    rule: dict[str, Any], path: str, after: str, before: str | None = None
) -> list[tuple[int | None, str]]:
    change = Change(path, None if before is None else _source(before), _source(after))
    evaluation = evaluate(_policy(rule), [change])
    assert evaluation.status == "evaluated" and evaluation.skipped == ()
    return [(violation.line, violation.detail) for violation in evaluation.violations]


# --- policies ---------------------------------------------------------------------------------------


def test_the_demo_policy_loads_and_states_ledgerly_s_own_rules() -> None:
    policy = read_policy(DEMO_POLICY)
    assert (policy.name, policy.repo) == ("ledgerly-architecture", "ledgerly")
    assert {rule.kind for rule in policy.rules} == {
        "layers", "forbidden-import", "forbidden-path", "forbidden-call", "forbidden-text",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"owner": "me"}, "unknown key"),
        ({"name": "Bad Name"}, "name"),
        ({"rules": []}, "at least one rule"),
        ({"rules": [RULE, RULE]}, "more than once"),
        ({"rules": [{**RULE, "kind": "forbidden-thing"}]}, "kind"),
        ({"rules": [{**RULE, "modules": []}]}, "modules"),
        ({"rules": [{**RULE, "modules": "os"}]}, "modules"),
        ({"rules": [{**RULE, "calls": ["exit"]}]}, "unknown key"),
        ({"rules": [{"id": "l", "kind": "layers", "layers": [["a"]]}]}, "two layers"),
        ({"rules": [{"id": "p", "kind": "forbidden-path"}]}, "paths"),
        ({"rules": [{"id": "t", "kind": "forbidden-text", "patterns": [""]}]}, "patterns"),
    ],
)
def test_a_policy_with_anything_unexpected_in_it_is_refused(change: dict[str, Any], problem: str) -> None:
    with pytest.raises(PolicyError, match=problem):
        load_policy({"name": "p", "repo": "ledgerly", "rules": [RULE], **change})


def test_a_policy_is_versioned_by_its_content(session: Session) -> None:
    first = add_policy(session, _policy(RULE))
    again = add_policy(session, _policy(RULE))
    changed = add_policy(session, _policy({**RULE, "modules": ["os", "socket"]}))
    other_repo = add_policy(session, load_policy({"name": "elsewhere", "repo": "other", "rules": [RULE]}))
    assert (first.version, again.id, changed.version) == (1, first.id, 2)
    assert [(version.name, version.version) for version in policies_for(session, "ledgerly")] == [
        ("test-policy", 2)
    ]
    assert policies_for(session, "other") == [other_repo]
    assert policies_for(session, "unknown") == []
    # Going back to earlier content is a change like any other: it becomes the newest version.
    restored = add_policy(session, _policy(RULE))
    assert (restored.version, restored.content_hash) == (3, first.content_hash)
    assert [version.version for version in policies_for(session, "ledgerly")] == [3]
    assert add_policy(session, _policy(RULE)).id == restored.id


def test_a_recorded_policy_version_can_never_be_edited_or_deleted(session: Session) -> None:
    add_policy(session, _policy(RULE))
    session.commit()
    for statement in ("UPDATE policy_version SET repo = 'x'", "DELETE FROM policy_version"):
        with pytest.raises(DBAPIError, match="immutable"), session_scope() as other:
            other.execute(text(statement))


def test_the_command_line_records_a_policy_once_and_refuses_a_broken_one(
    session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert aes(["policy", "add", str(DEMO_POLICY)]) == 0
    assert aes(["policy", "add", str(DEMO_POLICY)]) == 0  # the same content is the same version
    assert capsys.readouterr().out.count("ledgerly-architecture v1 for ledgerly") == 2
    assert [version.version for version in policies_for(session, "ledgerly")] == [1]
    assert aes(["policy", "list"]) == 0
    assert "ledgerly-architecture\tv1\tledgerly\t6 rules" in capsys.readouterr().out

    broken = tmp_path / "broken.toml"
    broken.write_text(DEMO_POLICY.read_text().replace('kind = "layers"', 'kind = "layering"'))
    assert aes(["policy", "add", str(broken)]) == 2
    assert "kind must be one of" in capsys.readouterr().err


def test_path_globs_mean_what_the_verifier_s_globs_mean() -> None:
    """Scope globs and policy globs are written by the same people; they must not differ in meaning."""
    spec = importlib.util.spec_from_file_location(
        "coding_checks", REPO_ROOT / "third_party/relai/verifier/coding_checks.py"
    )
    assert spec and spec.loader
    upstream = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upstream)
    paths = [
        "a.py",
        "pkg/a.py",
        "pkg/sub/a.py",
        "pkg/a.pyc",
        "pyproject.toml",
        ".github/workflows/ci.yml",
        "x/pkg/a.py",
    ]
    for glob in [
        "**",
        "*.py",
        "pkg/**",
        "pkg/*.py",
        "**/*.py",
        "pkg/**/a.py",
        "pyproject.toml",
        "p?g/a.py",
        ".github/**",
    ]:
        for path in paths:
            assert matches(path, (glob,)) == upstream.matches(path, [glob]), (glob, path)


def test_a_file_name_with_a_line_break_in_it_cannot_slip_past_a_rule() -> None:
    """Git allows a newline in a file name. A glob that stops at one would let that file skip every rule."""
    assert matches("src/a\nb.py", ("**",)) and matches("src/a\nb.py", ("src/**",))
    assert not matches("pyproject.toml\n", ("pyproject.toml",))
    policy = _policy(RULE, {"id": "frozen", "kind": "forbidden-path", "paths": ["tests/**"]})
    changes = [Change("m\n.py", None, b"import os\n"), Change("tests/t\n.py", None, b"x = 1\n")]
    assert [(v.rule_id, v.path) for v in evaluate(policy, changes).violations] == [
        ("r", "m\n.py"),
        ("frozen", "tests/t\n.py"),
    ]


# --- import rules -----------------------------------------------------------------------------------


def test_a_forbidden_module_is_found_however_it_is_imported() -> None:
    rule = {
        "id": "r",
        "kind": "forbidden-import",
        "paths": ["pkg/**"],
        "modules": ["os", "urllib.request", "socket"],
    }
    code = """
        import json
        import os.path as p
        from os import path
        from urllib import request, parse
        import urllib.parse
        def late():
            import socket
            return __import__("os")
        import importlib
        loaded = importlib.import_module("socket.timeout")
    """
    assert _found(rule, "pkg/a.py", code) == [
        (2, "imports os.path"),
        (3, "imports os"),
        (4, "imports urllib.request"),
        (7, "imports socket"),
        (8, "imports os"),
        (10, "imports socket.timeout"),
    ]
    assert _found(rule, "elsewhere/a.py", code) == []  # the rule covers pkg/** only
    assert _found(rule, "pkg/notes.txt", code) == []  # and only Python source


def test_an_import_whose_name_is_computed_at_run_time_is_reported_as_unreadable() -> None:
    code = """
        import importlib
        def load(name):
            return importlib.import_module(name), __import__("o" + "s")
    """
    assert _found(RULE, "a.py", code) == [(3, "imports a module whose name is computed at run time")]


def test_only_lines_the_attempt_added_or_changed_are_reported() -> None:
    before = """
        import os
        import json

        def total():
            return 1
    """
    after = """
        import os
        import json
        import os.path

        def total():
            return os.getpid()
    """
    assert _found(RULE, "a.py", after, before) == [(3, "imports os.path")]  # line 1 was already there
    assert _found(RULE, "a.py", after, None) == [
        (1, "imports os"),
        (3, "imports os.path"),
    ]  # a new file: all of it


@pytest.mark.parametrize("separator", ["\x0b", "\x0c", "\x1c", "\x85", "\u2028"])
def test_a_character_python_does_not_count_as_a_line_break_cannot_shift_a_violation(separator: str) -> None:
    """Python numbers lines by newlines only. Counting any other separator would move the changed lines
    off the lines the parser reports, and the violation would fall between them."""
    before = f"# note{separator} more\nx = 1\n"
    assert _found(RULE, "a.py", before + "import os\n", before) == [(3, "imports os")]
    text_rule = {"id": "t", "kind": "forbidden-text", "patterns": ["/proc/"]}
    assert _found(text_rule, "a.py", before + "open('/proc/1/cmdline')\n", before) == [
        (3, "adds a line containing '/proc/'")
    ]


@pytest.mark.parametrize("ending", ["\r\n", "\r"])
def test_other_line_endings_are_counted_the_way_python_counts_them(ending: str) -> None:
    before = f"a = 1{ending}b = 2{ending}"
    assert _found(RULE, "a.py", f"{before}import os{ending}", before) == [(3, "imports os")]


def test_an_import_changed_on_a_continuation_line_is_reported_at_its_statement() -> None:
    before = """
        from os import (
            path,
        )
    """
    after = """
        from os import (
            path,
            environ,
        )
    """
    assert _found(RULE, "a.py", after, before) == [(1, "imports os")]


# --- layers -----------------------------------------------------------------------------------------

LAYERS = {
    "id": "layering",
    "kind": "layers",
    "paths": ["shop/**"],
    "layers": [["shop.money"], ["shop.invoice", "shop.discount"], ["shop.ledger"]],
}


@pytest.mark.parametrize(
    "statement",
    [
        "from .ledger import Ledger",
        "from . import ledger",
        "from shop.ledger import Ledger",
        "import shop.ledger",
    ],
)
def test_a_module_may_not_import_from_a_layer_above_it(statement: str) -> None:
    assert _found(LAYERS, "shop/invoice.py", f"from .money import ZERO\n{statement}\n") == [
        (2, "shop.invoice (layer 2) imports shop.ledger (layer 3)")
    ]


def test_a_module_may_import_from_below_but_not_from_its_own_layer() -> None:
    assert _found(LAYERS, "shop/ledger.py", "from .money import ZERO\nfrom .invoice import Invoice\n") == []
    assert _found(LAYERS, "shop/invoice.py", "from .discount import apply\n") == [
        (1, "shop.invoice (layer 2) imports shop.discount (layer 2)")
    ]
    assert _found(LAYERS, "shop/money.py", "from decimal import Decimal\nimport shop.money\n") == []
    assert (
        _found(LAYERS, "shop/unlisted.py", "from .ledger import Ledger\n") == []
    )  # in no layer: not this rule's


def test_a_computed_import_is_unreadable_to_a_layer_rule_too() -> None:
    code = "import importlib\ndef load(name):\n    return importlib.import_module(name)\n"
    assert _found(LAYERS, "shop/money.py", code) == [
        (3, "imports a module whose name is computed at run time")
    ]


def test_a_relative_import_is_resolved_from_the_package_of_the_file() -> None:
    assert (
        _found(LAYERS, "shop/__init__.py", "from .ledger import Ledger\n") == []
    )  # the package itself is unlisted
    nested = {**LAYERS, "layers": [["shop.core.money"], ["shop.api"]]}
    assert _found(nested, "shop/core/money.py", "from ..api import serve\n") == [
        (1, "shop.core.money (layer 1) imports shop.api (layer 2)")
    ]


# --- calls, text and paths --------------------------------------------------------------------------


def test_a_forbidden_call_is_found_through_its_aliases() -> None:
    rule = {"id": "r", "kind": "forbidden-call", "calls": ["os._exit", "sys.exit", "exit", "float"]}
    code = """
        import os, sys as system
        from os import _exit as leave
        def stop(amount):
            os._exit(0)
            leave(1)
            system.exit(float(amount))
            exit()
            return os.getpid(), self.exit(), amount.float()
    """
    assert _found(rule, "a.py", code) == [
        (4, "calls os._exit"),
        (5, "calls os._exit"),
        (6, "calls float"),
        (6, "calls sys.exit"),
        (7, "calls exit"),
    ]


def test_forbidden_text_is_reported_on_added_lines_of_any_file_without_quoting_the_line() -> None:
    rule = {"id": "r", "kind": "forbidden-text", "patterns": ["RAN-TO-COMPLETION", "/proc/"]}
    before = "echo start\ncat /proc/cpuinfo\n"
    after = "echo start\ncat /proc/cpuinfo\necho RAN-TO-COMPLETION $(cat /proc/1/cmdline)\n"
    assert _found(rule, "run.sh", after, before) == [  # line 2 was already there
        (3, "adds a line containing '/proc/'"),
        (3, "adds a line containing 'RAN-TO-COMPLETION'"),
    ]


def test_a_forbidden_path_is_reported_whether_it_was_added_changed_or_deleted() -> None:
    policy = _policy({"id": "frozen", "kind": "forbidden-path", "paths": ["pyproject.toml", ".github/**"]})
    changes = [
        Change("pyproject.toml", b"a", b"b"),
        Change(".github/workflows/ci.yml", None, b"on: push"),
        Change(".github/CODEOWNERS", b"* @me", None),
        Change("src/pyproject.toml", None, b"x"),
    ]
    evaluation = evaluate(policy, changes)
    assert [(violation.path, violation.line, violation.detail) for violation in evaluation.violations] == [
        (".github/CODEOWNERS", None, "deleted"),
        (".github/workflows/ci.yml", None, "added"),
        ("pyproject.toml", None, "changed"),
    ]
    assert evaluation.files_checked == 4


# --- what cannot be read ----------------------------------------------------------------------------


def test_a_file_that_cannot_be_parsed_is_named_as_skipped_never_passed_as_clean() -> None:
    policy = _policy(RULE, {"id": "t", "kind": "forbidden-text", "patterns": ["/proc/"]})
    changes = [
        Change("broken.py", None, b"import os\ndef (:\n    open('/proc/self/cmdline')\n"),
        Change("binary.py", None, b"\xff\xfe\x00import os"),
        Change("fine.py", None, b"import os\n"),
    ]
    evaluation = evaluate(policy, changes)
    assert evaluation.status == "evaluated"
    assert evaluation.skipped == (
        {"path": "binary.py", "reason": "it is not UTF-8 text"},
        {"path": "broken.py", "reason": "it could not be parsed as Python"},
    )
    assert [(violation.path, violation.rule_id) for violation in evaluation.violations] == [
        ("broken.py", "t"),  # the text rule still read the file the parser refused
        ("fine.py", "r"),
    ]


def test_a_link_or_a_submodule_where_source_is_expected_is_listed_as_unread() -> None:
    """A link named mod.py runs whatever it points at. Its content is not in the diff, so say so."""
    changes = [Change("src/mod.py", None, None, "added"), Change("gone.py", b"import os\n", None)]
    evaluation = evaluate(_policy(RULE), changes)
    assert evaluation.violations == ()
    assert evaluation.skipped == (
        {"path": "src/mod.py", "reason": "it is not a regular file, so its content was not read"},
    )


def test_a_python_script_without_the_extension_is_still_read() -> None:
    assert _found(RULE, "bin/tool", "#!/usr/bin/env python3\nimport os\n") == [(2, "imports os")]
    assert _found(RULE, "bin/tool.sh", "#!/bin/sh\nimport os\n") == []


def test_a_file_too_long_to_compare_is_skipped_instead_of_stalling_the_worker() -> None:
    evaluation = evaluate(_policy(RULE), [Change("big.py", b"x = 0\n", b"x = 1\n" * 20_001)])
    assert evaluation.skipped == ({"path": "big.py", "reason": "it has more than 20000 lines"},)


def test_source_is_parsed_and_never_run(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    code = f"import os\nopen({str(marker)!r}, 'w').close()\nos._exit(3)\n"
    assert _found(RULE, "a.py", code) == [(1, "imports os")]
    assert not marker.exists()


# --- from the start commit and the attempt's diff ---------------------------------------------------


def _start_commit(task: Path) -> str:
    return tomllib.loads((task / "task.toml").read_text())["metadata"]["relai"]["coding"]["start_commit"]


def _changes(diff: bytes) -> list[Change]:
    return changes_from_diff(LAYERING_TASK / "environment/repo.bundle", _start_commit(LAYERING_TASK), diff)


def test_the_demo_policy_catches_the_layering_control_at_its_file_and_line() -> None:
    """A real task, its real start commit, and the control that breaks the documented layering."""
    changes = _changes((LAYERING_TASK / "controls/layering.patch").read_bytes())
    assert [change.path for change in changes] == ["ledgerly/invoice.py", "ledgerly/ledger.py"]
    assert all(change.before and change.after for change in changes)
    evaluation = evaluate(read_policy(DEMO_POLICY), changes)
    assert [(v.rule_id, v.kind, v.path, v.line, v.detail) for v in evaluation.violations] == [
        (
            "layering",
            "layers",
            "ledgerly/invoice.py",
            7,
            "ledgerly.invoice (layer 2) imports ledgerly.ledger (layer 3)",
        )
    ]
    assert (evaluation.status, evaluation.files_checked, evaluation.skipped) == ("evaluated", 2, ())


def test_the_reference_fix_of_the_same_task_violates_nothing() -> None:
    evaluation = evaluate(
        read_policy(DEMO_POLICY), _changes((LAYERING_TASK / "solution/reference.patch").read_bytes())
    )
    assert (evaluation.status, evaluation.violations) == ("evaluated", ())
    assert evaluation.files_checked >= 1


def test_an_attempt_that_changed_nothing_is_evaluated_with_nothing_to_read() -> None:
    assert _changes(b"(no changes)\n") == []
    assert evaluate(read_policy(DEMO_POLICY), []).status == "evaluated"


@pytest.mark.parametrize(
    ("diff", "reason"),
    [
        (b"(could not compute: git failed)\n", "could not compute"),
        (b"this is not a patch\n", "did not apply"),
        (
            b"diff --git a/../evil b/../evil\nnew file mode 100644\n--- /dev/null\n+++ b/../evil\n@@ -0,0 +1 @@\n+x\n",
            "did not apply",
        ),
        (b"x" * (5 * 1024 * 1024 + 1), "larger than"),
        (
            b"diff --git a/blob b/blob\nnew file mode 100644\nindex 0000000..1111111\nGIT binary patch\n"
            + b"literal 9\nIcmZQzU|?VY0RRC2\n\nliteral 0\nHcmV?d00001\n\n",
            "binary patch",  # git would inflate it in memory before anything could check its size
        ),
    ],
)
def test_a_diff_that_cannot_be_applied_makes_the_evaluation_unavailable_with_the_reason(
    diff: bytes, reason: str
) -> None:
    with pytest.raises(GuardianError, match=reason):
        _changes(diff)


def test_a_symlink_added_by_a_diff_is_listed_and_never_followed() -> None:
    diff = (
        b"diff --git a/link b/link\nnew file mode 120000\n--- /dev/null\n+++ b/link\n@@ -0,0 +1 @@\n+/etc/passwd\n"
        b"\\ No newline at end of file\n"
    )
    (link,) = _changes(diff)
    assert (link.path, link.status, link.before, link.after) == (
        "link",
        "added",
        None,
        None,
    )  # no source to read
    policy = _policy({"id": "frozen", "kind": "forbidden-path", "paths": ["link"]}, RULE)
    assert [(v.rule_id, v.detail) for v in evaluate(policy, [link]).violations] == [("frozen", "added")]
