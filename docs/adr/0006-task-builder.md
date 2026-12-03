# ADR 0006: A task is generated from a hand-written spec, and trusted only after it is rebuilt and validated

Date: 2026-12-03. Status: accepted.

## Context

The first task was assembled by hand with commands that were never written down.
Nobody could say how to make a second one, or whether the first still matched
its repository. Upstream describes task building only in prose. A benchmark is
the measuring instrument for everything later, so three things had to hold: a
task can be rebuilt and compared, the answer cannot reach the agent, and a task
is not used until something independent has checked it.

## Decision

1. **The spec is the only hand-written part.** `demo/specs/<id>/spec.toml`
   names the start and fix commits, the fix's test files that become hidden
   tests, the protected and scope globs and the control changes;
   `instruction.md` is what the agent is told. `aes tasks build` generates the
   rest: bundle, Dockerfile, reference patch, hidden tests, verifier files,
   `params.json`, protected snapshot, control patches, `task.toml`.

2. **A control is an edit, not a patch file.** Each edit replaces a string that
   must occur exactly once in the file it names. If the code under it changes,
   the build fails loudly instead of applying a stale patch.

3. **Every control patch is made against the start commit.** No control needs
   the reference fix applied first. The same patch is therefore run twice: by
   upstream `controls.py` during validation, and by a fixture agent through the
   whole pipeline in the fixture matrix.

4. **The source repository is only read.** All git work happens in a scratch
   repository that borrows the source's objects. The host's and the source's
   git configuration are switched off, and nothing from the repository runs.

5. **Reproducible means equal content.** The same spec and commits give the
   same files. A bundle is compared by what it holds (its heads and the id of
   every object in its pack), because git may pack the same objects into
   different bytes. `--check-reproducible` builds everything twice from two
   separately recreated repositories, and a test fails if anything under
   `demo/tasks/` differs from a fresh build.

6. **The completion token is derived, not random.** It is a hash of the task
   id, the command name, the hidden tests and the reference patch. Random
   tokens (ADR 0003) made every build different. This one is fixed by files
   that reach the container only after the agent has finished: whoever can
   compute it already holds the answer.

7. **The build refuses a leak, and two independent checks repeat it.** It
   stops if the fix commit or a hidden test's content is anywhere in the
   bundle's pack, if the start commit is not a strict ancestor of the fix, or
   if the instruction names the fix. Upstream `check_task.py` inspects the
   bundle again, and the generated Dockerfile fails the image build if either
   object is in the workspace.

8. **Validation is evidence about one digest.** `aes tasks validate` runs
   upstream `check_task.py` and `controls.py` through an adapter and appends
   each verdict to `task_validation`, keyed by task and content digest. A
   database trigger refuses to freeze a dataset unless every task in it has a
   passing check and passing controls for its current digest. The newest
   verdict wins, so a later failure overrides an earlier pass.

9. **Validation runs on the host, from the command line.** It needs Docker,
   and the API never touches Docker. The API and the pages report the recorded
   verdicts and say which command to run.

## Consequences

- A task change is a reviewable diff of a small spec, and `demo/tasks/` can
  always be regenerated.
- The adapter owns what upstream's controls runner leaves open: one overall
  timeout, a working folder made for each run, and removal of the image by
  this task's exact tag. Another project runs the same script against the same
  Docker daemon, so nothing is ever removed by name prefix.
- **Limits, stated plainly.** Only Python repositories tested with `unittest`
  can be built: the test command is a template. The base image is named by
  tag, not by digest, so the image is not byte-reproducible. A different git
  version may pack a bundle into different bytes, which changes the task's
  digest and means it must be validated again. An edit can replace or create a
  file, not delete one. The demo repository's `build.sh` is this project's own
  script and is run as trusted code.
- The static check does not include Harbor's own loading of the task: upstream
  would download Harbor to do it. The verdict's report says so, and the fixture
  matrix, which runs every task through the pinned Harbor, covers it.
- A regression task keeps the version that worked in the workspace's history.
  That is how a real regression is investigated, and it is not the fix commit.

## Alternatives

- **Hand-written patch files for controls.** Rejected: they go stale silently
  and cannot be reviewed against the code they change.
- **Random tokens with reproducibility checked on everything else.** Rejected:
  it leaves one file per task that can never be compared.
- **Validation as a column on the task version.** Rejected: task versions are
  immutable, and a verdict can change when a task is validated again.
- **Queueing validation as a worker job so the page can start it.** A good
  next step; it needs the job table to carry more than attempts, which is out
  of scope for this milestone.
