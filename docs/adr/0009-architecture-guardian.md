# ADR 0009: Architecture policies are versioned and applied on the host to what an attempt changed

Date: 2026-12-03. Status: accepted.

## Context

Tests say whether a change works. They do not say whether it respects the repository's
structure: a layer importing upwards, a library that starts processes, a change to a file the
project says to leave alone. ADR 0003 also left a gap for a host-side rule: code that ends the
interpreter early or reads the grader's marker. Whatever checks this reads code an agent wrote,
so it must not run that code.

## Decision

1. **A policy is a strict TOML file** naming a repository and its rules. An unknown key, kind
   or duplicate id is refused: a misspelled rule must not silently switch itself off.
2. **Five kinds of rule.** Three read Python through `ast`: `forbidden-import` (modules per
   path glob, including `__import__` and `importlib.import_module`), `layers` (a module may
   import only from layers below its own) and `forbidden-call` (dotted names, through import
   aliases). Two read anything: `forbidden-path` and `forbidden-text` on added lines.
3. **A policy is versioned by content.** `aes policy add` records the next version unless the
   content equals the newest one. Going back to earlier content is a new version too, so the
   newest version is always what the file last said. Rows never change. A stored violation
   names the policy version that found it, with the file and the line.
4. **Evaluation runs in the worker when an attempt ends**, with the newest version of every
   policy for the task's repository. The changed files are rebuilt from the task's bundle and
   the attempt's diff with git plumbing in a private index: no working tree, no hooks, no
   configuration, no path outside the repository. Source is parsed and never imported.
5. **Only lines the attempt added or changed are reported.** A rule the repository already
   broke before the attempt is not the attempt's violation.
6. **Not evaluated is not clean.** A diff that does not apply, is too large, carries a binary
   patch or was never written gives an `unavailable` result with the reason. A file that
   cannot be read is listed as skipped: unparsable, not text, longer than 20,000 lines, or a
   link or submodule whose content the diff does not carry. An import whose name is computed at
   run time is reported as unreadable, by the import rules and the layer rules alike.
7. **Lines and paths are counted the way Python and git count them.** Lines break only where
   Python's parser breaks them, so a form feed in a comment cannot move a violation off its
   line. A path is matched whole, newline included. A script with a Python shebang is read as
   Python whatever its name.

## Consequences

- The demo policy states ledgerly's own `AGENTS.md` rules. Applied to the benchmark's 54
  patches (11 reference fixes and 43 controls) on 2026-12-03, it reported two: the layering
  control (`ledgerly/invoice.py` line 7) and the control that edits `pyproject.toml`. The
  other 52 were evaluated and clean.
- **This is a linter, not a sandbox.** A name assembled at run time, a `getattr` chain or
  `exec` gets past it. It narrows what goes unnoticed; it does not prevent anything, and it
  does not change a score.
- Decision 7 and half of decision 6 came from the independent security review. It hid a
  forbidden import three ways in a few minutes: a newline in the file name, a vertical tab in
  a comment, and a link named `mod.py`. Each reported "evaluated, no violations" before.
- Module names come from paths relative to the repository root, so a `src/` layout needs its
  rules written with the `src.` prefix. Only Python is parsed.
- A policy change does not re-evaluate earlier attempts. Their results stay tied to the
  version that produced them.

## Alternatives

- **Run an existing linter inside the trial.** Rejected: the agent controls that environment,
  and the result would be one more thing it could forge.
- **Evaluate the whole tree after the change.** Rejected: it would blame an attempt for what
  was already there, and reading unchanged files buys nothing.
- **Regular expressions over the diff for import rules.** Rejected: aliases, relative imports
  and multi-line statements make text matching wrong in both directions.
