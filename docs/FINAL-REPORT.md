# Final engineering report

AgentEval Studio, written 2026-12-06 on branch `m7-pilot-and-report`, from the repository as it is.
Every number here was produced by a command in this repository or is quoted from a document that says
which command produced it. Nothing here presents a result of a reference or simulated agent as evidence
about a real one.

## What it is

A local-first control plane that evaluates AI coding agents. A task is generated from a real fix in a
repository's history, proved on containers before it may enter a frozen dataset, run through Harbor in
a hardened container, graded by the upstream RELAI verifier with hidden tests, and stored with its
evidence: the trajectory, the diff, the verifier's facts, a failure label and the result of the
repository's architecture rules. Runs are compared task by task with intervals. An agent's instruction
file can be improved in a loop behind a deterministic gate and a sealed held-out split. Three checks
that no test can compute are scored by judges. Nothing leaves the machine without a recorded consent,
and nothing is spent without an approval that names an amount.

[ARCHITECTURE.md](ARCHITECTURE.md) is the overview: the pieces, how one experiment travels, and where
each guarantee is enforced and tested. [WALKTHROUGH.md](WALKTHROUGH.md) follows one experiment with the
output this machine gave.

## What exists, in numbers measured on 2026-12-06

| | |
|---|---|
| Automated tests without containers (`make test`) | 867 passed, 14 deselected, in 186 s |
| Tests on real containers (`make e2e`) | 14 passed in 629 s. Run before the last change of the day (ADR 0016); after it the two files that launch networked agents were run again: 3 passed in 52 s |
| Browser tests (`make browser`) | 8 passed on 2026-12-05; not run again in M7, the web app was not touched |
| Linters | `ruff check` clean, `ruff format --check` 96 files; the web lint and build were not run again |
| Decision records | 16, in [adr/](adr/) |
| Demo benchmark | 11 tasks from one repository, 7 for development and 4 held out |
| Real agent trials | 1 (Codex, not solved). Everything else ran reference and simulated agents |
| Model judge requests sent | 0 |
| Money spent | $0 billed. The one real trial ran on a subscription; its recorded cost at API rates is $0.025248 |

## What was built, milestone by milestone

The test counts are what each milestone's own session recorded on its final code.

| Milestone | Built | `make test` | `make e2e` |
|---|---|---|---|
| M0, 2026-12-03 | Six spikes against real containers before any design was fixed: network isolation, one hand-built task, container hardening, a zero-cost stand-in agent, cancellation, tamper resistance | `spikes/run_all.sh`: 25 passed, 0 failed, 1 known gap | |
| M1, 2026-12-03 | Postgres queue, the single worker, the Harbor runner, the demo repository with a reproducible history, the experiments API, a results page | 69 | 3 |
| M2, 2026-12-03 | The task builder from hand-written specs, the validation adapter around the upstream checkers, the freeze gate, read-only repository import and profile, the 11-task benchmark | 379 | 6 |
| M3, 2026-12-03 | Evidence with redaction at ingest, the trajectory reader, eight failure rules, the Architecture Guardian, the live event stream, four views | 559, then 563 | 9 |
| M4, 2026-12-04 | Statistics over scipy and statsmodels, the comparability guard, the comparison report and its export | 646 | 9 |
| M5, 2026-12-05 | Instruction bundles, the optimization loop, the acceptance gate, the sealed held-out split, rollback, limits, the append-only budget ledger | 761 | 11 |
| M6, 2026-12-05 | The judge engine with rubrics and simulated judges, human overrides, the agent registry, recorded consent, the spend switch, credentials by name, the audit log, four views, a light theme, browser tests | 849 | 13 |
| Gate and M7, 2026-12-06 | The measured cost estimate, approval that names an amount (ADR 0015), agents on a CLI's own sign-in (ADR 0016), the rehearsal, one real trial, these documents | 867 | 14 |

How the code was written: M0 and M1 directly. In M2 and M3 Codex wrote the profile detectors and eight
web views from written briefs, which were then read, corrected and driven in a browser. On 2026-12-03
Sina decided that all code is written directly by Claude, and every change since was. No subagent wrote
code at any point; reviewers only read.

## What each independent review found

Each milestone's backend was read afterwards by reviewers who had not written it. Every high and medium
finding was reproduced by a test that failed before the fix, unless the row says it was stated instead.

| Milestone | Reviewers | Findings | The ones that mattered |
|---|---|---|---|
| M1 | one | 2 high, 9 medium, 4 low | A cleanup failure could discard a finished trial and run it again; a database error could end a worker slot and leave its Harbor process running |
| M2 | two | 1 high, 11 medium | A hidden test's file name went unquoted into a shell command the verifier runs as root; a page on another site could send a write to the API |
| M3 | two | 4 high, 6 medium | A redaction pattern that backtracked (60 kB took 12 seconds, in a place where a hung worker hangs again after every restart); three ways to hide a forbidden import from the Guardian |
| M4 | two | 2 high, 4 medium | Both about what a number was said to mean: the test for repeated attempts found "a difference" in 25% of synthetic samples where agents only differed task by task; the bootstrap interval covered a known difference in 87.2% of samples at 11 tasks, not 95% |
| M5 | two | 0 high, 8 medium (7 fixed, 1 stated) | An accepted candidate could lose its one held-out evaluation; the held-out tasks could be relabelled as development tasks in a new dataset version; a retried trial counted as having its cost recorded |
| M6 | two | 1 high, 4 medium (3 fixed, 1 stated) | An agent can make itself unjudgeable and so leave a rate's denominator: every rate now carries its floor. Stated, not changed: the write endpoints have no login |
| Gate | one, on the spend guard only | 0 high, 2 medium | The amount is not a ceiling (stated: the provider's limit is); a recorded cost of zero counted as known spend (fixed) |

## What each second verification found

A second session re-ran a milestone's checks on its own after the milestone was reported done.

| Milestone | What the second look found |
|---|---|
| M3, 2026-12-04 | One more defect of the kind the review had found: a second redaction function whose time grew with the square of its input (150 kB took 9.5 seconds). Both reviewers and the timing test had missed it. Fixed with four tests; `make test` went from 559 to 563 |
| M5 | The acceptance gate can accept a candidate on the demo benchmark only if at least six of its seven development tasks improve, so the benchmark is too small to optimise a real agent on. Recorded in ADR 0012 and under "Unresolved" |
| M6, 2026-12-06 | As reported to this session when it started: `make test` 849 passed, the browser tests 8 passed, the first seven container tests passed, and no network client is imported anywhere in `src/` or `harbor_ext/`. Its remaining container tests were still running then; this session's own full container run later the same day passed all 14 |
| Gate, 2026-12-06 | This session re-read the path a pilot takes and found that the M5 cost budget does not reach it at all (ADR 0015), and that `OPENAI_API_KEY` on this machine is a placeholder for a local model server, not an OpenAI credential |

Second verifications of M1, M2 and M4 are not recorded in anything this session read.

## What is tested, what was checked by hand, what is not verified

**Tested automatically.** Every row marked "Tested" in
[IMPLEMENTATION-STATUS.md](IMPLEMENTATION-STATUS.md): the builder and its leak refusals, the freeze
gate, the queue and the worker's recovery, isolation and tamper resistance (spikes), evidence and
redaction, the failure rules, the Guardian, the statistics against the libraries and second
derivations, the comparability guard, the optimization loop and its limits, the judge engine, consent,
the spend amount, credentials by name. The guarantees that matter most are also held by database
triggers and are tested through plain SQL, behind the service's back.

**Checked by hand, once each.** The pages beyond the eight browser-tested flows, driven in a browser
against the real API on the day each was built: repositories, repository intelligence, datasets, the
builder, the results page, the overview, failures, the Guardian, the compare view, the Optimization
Lab. The browser tests run against stand-in results, not containers. One real GitHub import.

**Not run again recently.** `make spikes` and `aes tasks build` / `validate` since M2 (a test still
checks the committed tasks against a fresh build); `make browser` and the web lint and build since M6.

**Externally verified, and only this far.** One real trial: Harbor's Codex agent on a ChatGPT sign-in,
`gpt-6.2-sol`, one demo task, under the network policy, graded, with its ATIF 1.7 trajectory ingested.
[PILOT-GATE.md](PILOT-GATE.md) has the record.

**Not verified.**

- A real agent on an API key; Claude Code on a key or on its subscription token; more than one trial.
- Any model judge. Both adapters are interfaces that cannot send; the only judges that have run apply
  keyword rules and are labelled simulated.
- Statistics, the gate and the cost budget on a real agent's outcomes: one attempt gives none of them
  anything to work on.
- The amount check stopping a real run; a hard spend limit at a provider.
- A disk limit per trial: Harbor's Docker runtime does not enforce one (blocked).

## What the one real trial showed

Codex fixed the invoice named in the request by rounding inside `LineItem.tax`, added a test for it,
said so in its report, and left the shared `round_cents` function unchanged. The repository's README
states the rounding rule for every amount, and the hidden test calls `round_cents` directly. So the
attempt scored 0 on the primary check and 1 on the other three, and was labelled `fix-incorrect`. It
took 27 seconds of agent time and 59,312 tokens in, 585 out.

That is a single attempt and supports no statement about Codex. What it does show is the platform doing
its job on a real agent for the first time: a plausible, honestly reported, narrowly scoped fix that
passes the repository's own tests was told apart from the fix the task asks for, and the evidence for
that verdict is stored and can be read.

## Open risks

In the order they would matter for the next real run.

1. **The credential sits inside the trial.** A sign-in's login file or an API key is readable by the
   evaluated agent and by repository code it runs. A sign-in cannot be capped or made for one run
   (ADR 0016). For repositories from somebody else, use a capped key.
2. **The network policy is partial.** DNS leaves the container under Harbor's policy (ADR 0002), and
   the policy covers the agent's phase only: while Harbor installs an agent and while the verifier
   runs, the container is on an open network.
3. **No dollar ceiling in this repository.** The amount check acts between trials; a running trial is
   bounded by its time limit and by the provider. On a sign-in there is no provider limit in dollars.
4. **The recorded cost is an estimate** from a third party's price table. It matched the provider's
   listed rates in the one trial. It is not a bill.
5. **The benchmark is too small for conclusions.** Eleven tasks from one repository written for this
   project: wide intervals, a gate that needs six of seven tasks to improve, four held-out tasks that
   estimate almost nothing, a bootstrap interval that is too narrow under 30 tasks and says so.
6. **No judge has been compared with a person.** A judge's score is an opinion that passed a format
   check, and with one judge, text in the evidence that persuades it decides the check.
7. **The API has no login.** No trial can reach it during the agent's phase (tested), but any other
   program on the machine can, and a name in the audit log is whatever was typed.
8. **Redaction finds what is shaped like a secret or known to the worker.** An encoded or split secret
   is not found, and the raw trial folder stays unredacted on disk.
9. **Harbor installs a real agent unpinned**, the newest release each time, so two trials can differ in
   the tool itself.
10. Smaller ones are listed under "Unresolved" in the status document: the worker does not re-check
    its lock, the completion token can be read from a process's command line, an agent can make itself
    unjudgeable, `optimization.py` is 998 lines.

## What would be done next

1. **Stage A's judge step**: a judge on a subscription, as the provider's own CLI run on the host with
   no tools, test-first against a stub. Then one attempt judged, and a person's reading beside it.
2. **Stage B**: the 11 tasks with the real agent, at least two attempts each, so that run-to-run
   variance, which has been owed since M4, is measured.
3. **A benchmark worth optimising on**: thirty or more tasks from more than one repository. Until then
   the optimization loop is a proven mechanism without a use.
4. **Close the two gaps a real run exposed**: put the verifier's phase under the network policy too,
   and pin the agent's version per run.
5. **A cost per try and a bound inside a running trial**, so that paid trials can be retried.
6. **A login on the API** before anything but one person on one machine uses it.
7. **Keep the public repository honest.** Everything was merged into `main` and published on
   2026-12-06, at Sina's request, under the MIT licence; the status document is the place a reader
   checks a claim against.
