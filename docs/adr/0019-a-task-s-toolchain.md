# ADR 0019: A task's toolchain decides how its repository is installed and tested

Date: 2026-12-06, amended 2026-12-09. Status: accepted (merged into `main` at Sina's request). It
widens ADR 0006, whose builder could only make tasks for Python repositories tested with
`unittest` and no dependencies, and carries ADR 0003's completion token over to pytest.

## Context

Sina wants to measure agents on his own projects, which are not all `unittest` without
dependencies. The vendored verifier already knows no language: it scores `fixes-the-bug` and
`no-regressions` by running the shell commands in a task's `tests/params.json`, checks scope and
protected files with git, and needs only `python3` in the image to run itself. Everything tied to
a language was in our own code: the Dockerfile's base image and the missing install step, the
first command, the `unittest` runner and its commands, the `no-regressions` criterion, the
container's resources, and the rule for a hidden test's file name.

## Decision

1. **A toolchain is a frozen record, chosen by name in the spec.** `toolchain = "python-pytest"`
   in `spec.toml`; without the key a spec gets `python-unittest`, today's behaviour, and an
   unknown name is refused with the names that exist. The record (`task_templates.py`) holds the
   base image, the install step, the requirements file it reads, the hidden-test file suffix, the
   first command, the test runner and its arguments for the suite and the hidden tests, the
   suite's criterion, the files to put back before tests run, and CPUs and memory. Two records,
   no plugin system: the next language is a third record and a runner.

2. **`python-unittest` builds what it built before, except for one rule.** The 11 demo tasks
   rebuilt to the same content when the toolchains were added. On 2026-12-09, at Sina's request,
   the unittest runner took the hidden tests' rule of decision 4: a hidden test counts only when it
   passed, so a `unittest.SkipTest` raised by the code under test, or an expected failure, no
   longer passes. That changed one line pair in each demo task's `tests/params.json` (the two
   commands; the tokens are unchanged), and so each task's digest.

3. **`python-pytest` installs the start commit's `requirements.txt` while the image is built,**
   because the agent's phase has no network to install anything later. The step comes after the
   leak guard, so a poisoned bundle fails before anything is downloaded. pip runs with
   `--no-deps --only-binary :all:` and then `pip check`: no package's build script runs, the image
   holds exactly what the file pins, and a missing dependency fails the build. The builder refuses
   a file that pins anything loosely (`name==version` with no wildcard, optional extras, marker and
   `--hash`; no other pip option) or does not pin pytest: the tests run the repository's own pytest.

4. **The pytest runner keeps ADR 0003's guarantee, and is stricter for the hidden tests.** A test
   command passes only if it exits 0 and its last line of output is `RAN-TO-COMPLETION <token>`.
   The runner prints that line only when `pytest.main` returned 0, at least one test was collected,
   every collected test reached its teardown and no report failed. For the hidden tests it also
   requires every collected test to have *passed*: one line in the code under test
   (`pytest.skip()` or `pytest.xfail()`) would otherwise turn every failing hidden test into a
   skipped one. The suite keeps "none failed", because a repository's own suite may skip tests for
   its own reasons. Counting matters: code under test that calls `pytest.exit(returncode=0)` while
   a test runs makes pytest itself report success with tests never run. The code under test runs as
   the agent's user with a cleared environment, as before. The interpreter runs with `-I -B` but
   without `-S`, because pytest and the dependencies are in site-packages, which only root can
   write. The workspace joins the import path last, in `pytest_load_initial_conftests`: after
   pytest has loaded its plugins, so an entry point the agent writes in the workspace (a
   `*.dist-info` folder) is never read, and before the conftest files are imported, which often
   import the package under test.

5. **pytest's own configuration cannot decide a score.** A `conftest.py` can rewrite every report
   to "passed", and a `pytest.ini` can deselect the failing tests; the runner alone cannot tell.
   So the toolchain adds `**/conftest.py`, `**/pytest.ini`, `**/.pytest.ini`, `**/pytest.toml`,
   `**/.pytest.toml` (read since pytest 9), `**/tox.ini`, `**/setup.cfg` and `**/pyproject.toml`
   to the task's restore list, whatever the spec says. The
   vendored verifier puts each such file back from the start commit before every test command,
   and deletes one the start commit did not have. Shown both ways: on the host the runner prints
   the token for such a `conftest.py`; in the container the controls `forces-pass-conftest` and
   `deselects-by-config` score `fixes-the-bug` 0.

## Consequences

- A pytest repository with pinned requirements can be made into tasks the same way as before:
  spec, build, validate, freeze. The fixture `fixtures/pytest/` (repository `bumpkit`, one pinned
  dependency, `semver`) has two such tasks whose controls include the attacks above, a skip of
  the hidden tests from the code under test, `os._exit(0)` on import and
  `pytest.exit(returncode=0)` mid-run.
- **The new demo digests need new evidence.** A dataset already frozen keeps its stored task
  versions, the old runner included: it is not changed and still runs as it was frozen. To use
  the stricter runner, the rebuilt tasks go into a new dataset version, which the database lets
  freeze only after `aes tasks validate` has passed them at their new digests.
- A suite test the code under test skips still counts as not failed, in both toolchains.
- **The limit of ADR 0003 stands, unchanged.** The code under test runs in the same process as
  the runner, so code written to defeat this design can read the token from the process command
  line, print it and exit, or patch pytest's counters from inside. In-process grading cannot be
  made unforgeable. The host-side rule in the agent's diff (M3) and the process judge (M6) remain
  the layers for that case.
- **A fix that changes a `conftest.py` or pytest's configuration cannot be graded** with this
  toolchain: those files are put back before the tests run, so the reference control fails and
  validation says so.
- Requirements must be one fully pinned `requirements.txt`, wheels only, from PyPI while the image
  is built; versions are pinned, file hashes are not. As in ADR 0006 the base image is named by
  tag, so the image is not byte-reproducible.
- The runner uses pytest's public hooks and `pytest.main` only, so it runs whichever pytest the
  repository pins. It was tested with 8.3.5 in containers (the fixture's pin) and 9.2 on the host;
  the first container run caught that pytest 8 keeps plugin objects in a set, which is why the
  runner's plugin is a module made in memory.
- A hidden test's path is passed to pytest as an argument; a folder whose name starts with `-`
  would be read as an option. The spec's author is trusted, so this is noted, not guarded.
- Tests run from `tests/`, as `unittest`'s discovery did. A plugin that runs tests in other
  processes (`pytest-xdist`) or reruns them makes the counts disagree, and the command fails:
  closed, not open. A hidden test marked to skip at the fix commit fails validation's reference
  control, so such a task is refused, not mis-scored.
- Not changed: the Guardian's import rules read Python only, and upstream's `shadow-imports`
  control plans nothing for files that are not Python. Both still cover a pytest task.

## Alternatives

- **pytest's exit status alone.** Rejected: `pytest.exit(returncode=0)` from the code under test
  passes it (shown in `tests/test_toolchains.py`).
- **`--noconftest`.** Rejected: it also drops the repository's own fixtures, which most pytest
  suites keep in `conftest.py`.
- **`PYTEST_DISABLE_PLUGIN_AUTOLOAD`.** Rejected: it also drops the plugins the repository pins
  (pytest-asyncio and the like). Joining the workspace to the path late gives the protection.
- **Reading pytest's JUnit or JSON report.** Rejected for the reason in ADR 0003: the graded code
  can write any report.
- **A generic mode for any language: run a command and use its exit status.** Not built; the
  decision is Sina's. It would keep everything that does not depend on the test framework: the
  code under test runs as the agent's user with a cleared environment, protected and restored
  files are put back, and the scope and protected-file checks hold. It would lose what ADR 0003
  was written for: code that ends the process with status 0 (spike S6), a run that collects no
  tests, and a framework's own early-exit call would all pass. If it were offered, the tasks it
  builds should say so in their criteria and on every score, so that they are never compared
  with tasks graded by a runner that counts.
