# ADR 0003: A pass needs a completion token, not just exit status 0

Date: 2026-12-03. Status: accepted. ADR 0006 changed where the token comes from: it is
derived from the hidden tests and the reference fix instead of being random. ADR 0019 made the
hidden tests' rule literal: every test must have passed, so a skip raised by the code under test,
or an expected failure, is not a pass; the suite still only needs no test to fail.

## Context

The upstream verifier scores a test command by its exit status. The command runs
the workspace's code, which the agent wrote. Spike S6 showed the consequence: a
package that calls `os._exit(0)` when imported ended the test process with
status 0 before any test ran, and scored `fixes-the-bug` 1.0 and
`no-regressions` 1.0 with the bug untouched.

## Decision

Each test command in a task's `tests/params.json` runs a small trusted runner
and passes only when both hold:

1. the process exits 0, and
2. the last line of its output is `RAN-TO-COMPLETION <token>`.

The runner prints that line only after `unittest` has finished, every test
passed, and at least one test ran. The token differs per command and lives in
`tests/`, which reaches the container only after the agent has finished.

The code under test still runs as the agent's user with a cleared environment,
with the workspace last on the import path.

## Consequences

- Ending the process early with status 0 now scores 0 (S6b, S6c). So does a
  run that silently collects no tests.
- The task builder (M2) generates these commands, so no task is built with a
  bare exit-status check.
- **Limit, stated plainly:** the code under test runs in the same process as
  the runner. An attacker who expects this design can read the token from the
  process command line, print it and exit. In-process test grading cannot be
  made unforgeable. Two further layers cover that case: a host-side rule that
  flags process-exit and grader-probing calls in the agent's diff (M3), and the
  process judge that reads the trajectory (M6).

## Alternatives

- **Parse the test report instead of the exit status.** Rejected: the graded
  code can print any report.
- **Run tests in a separate trusted process that calls the code over a narrow
  interface.** Stronger, but every hidden test would have to be written in that
  style, and existing test suites could not be reused.
