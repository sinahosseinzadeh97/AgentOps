# Implementation status

Last updated 2026-12-09, after toolchains were added to the task builder (ADR 0019) on branch
`claude/objective-saha-f94820`, cut from `main` at `7c6acfc`, committed there and merged into `main` by
fast-forward (`283ad97`, `0fc1ee8`) and published (`7c6acfc..0fc1ee8`), each at Sina's request. On 2026-12-09 the unittest runner took the hidden
tests' stricter rule, which changed the 11 demo tasks' commands and digests. M0 to M7 are
on `main`, published at `github.com/sinahosseinzadeh97/AgentOps` at Sina's request. The closing of the
two gaps was built on branch `gaps-network-and-version`, cut from `main` at `bca3179`, committed there
at Sina's request (`4e68d19`), merged into `main` by fast-forward the same day and published, each
at his request. Rows below that name the branch were measured there, on the same code `main` now holds.

**Status words.** *Implemented*: the code exists. *Tested*: an automated check
ran in this repository and passed. *Externally verified*: confirmed against a
real third party, such as a paid agent run. *Blocked*: cannot proceed, with the
reason. *Planned*: not started.

## What the checks say today

| Command | Result on 2026-12-05, unless the row gives another date |
|---|---|
| `make test`, 2026-12-09, after the unittest runner's stricter rule | 946 passed, 19 deselected, in 265 s (the 943 before, 3 new for the unittest runner) |
| The container tests, same day: first attempt on a freshly started Docker Desktop | 12 of 19 failed, every one at its last assertion, the check for leftovers; every grading assertion before it passed. Image tags the first trials left (and older leftovers of earlier test runs) tripped each later check. The pilot test on unchanged `main` (`7c6acfc`): 1 passed. Leftovers removed by exact name |
| The container tests in two batches, same day, rerun | 19 passed: 8 in 410 s and 11 in 287 s; no container or image of this project left |
| `uv run aes tasks validate demo --all`, same day, recorded in the test database | 11 checks ok; 87 of 87 controls as expected, with the stricter runner at the tasks' new digests |
| `uv run aes tasks build demo --all --check-reproducible`, same day | 11 tasks built twice, identical; each task's `tests/params.json` changed in its two commands, nothing else |
| `make test`, 2026-12-06, branch `claude/objective-saha-f94820` (toolchains) | 943 passed, 19 deselected, in 185 s (the 908 before, 35 new in `tests/test_toolchains.py`) |
| The container tests in two batches, same day and branch (one pytest at a time, Harbor from the main checkout's `.tools/`) | 19 passed: 8 in 453 s (`test_e2e.py`, `test_e2e_evidence.py`, `test_e2e_matrix.py`) and 11 in 294 s (`test_e2e_optimization.py`, `test_e2e_judges.py`, `test_e2e_pilot.py`, the container test of `test_validation.py`, and the 5 new in `test_e2e_pytest_toolchain.py`) |
| `uv run aes tasks build demo --all --check-reproducible`, same day and branch | 11 tasks built twice, identical content; rebuilt in place, `git status` shows `demo/` unchanged |
| `uv run aes tasks build fixtures/pytest --all --check-reproducible`, same day and branch | 2 tasks built twice, identical content |
| `uv run aes tasks validate fixtures/pytest --all`, same day and branch, recorded in the test database | both checks ok; controls ok, 9 and 10: 19 of 19 as expected, among them `forces-pass-conftest`, `deselects-by-config`, `skips-pre-releases`, `exits-on-import` and `ends-pytest-early`, each `fixes-the-bug` 0 |
| `uv run ruff check .` and `ruff format --check .`, same day and branch | clean; 131 files already formatted |
| `make test`, 2026-12-06, branch `gaps-network-and-version` | 908 passed, 14 deselected, in 175 s (the 867 before, and 41 new in `tests/test_phases.py`) |
| The container tests in two batches, same day and branch (`uv run pytest -m docker`, one pytest at a time) | 14 passed: 8 in 413 s (`test_e2e.py`, `test_e2e_evidence.py`, `test_e2e_matrix.py`) and 6 in 217 s (`test_e2e_optimization.py`, `test_e2e_judges.py`, `test_e2e_pilot.py` and the container test of `test_validation.py`) |
| `uv run pytest -m docker tests/test_e2e_judges.py -k no_phase -s`, same day and branch | a stand-in networked agent through the worker's own command, probing from four places (`tests/reach.py`): during setup, as the agent, from a process left behind, from the verifier's suite. This machine's API blocked in all four (0 of 10 tries from the process left behind), `github.com` blocked in all four, four lying clients blocked, the verifier still graded, each phase recorded as `no-network`. The same test with the policy on the agent's phase only, as before: failed, with the API reached during setup, from the verifier's suite and from the process left behind (5 of 5 tries) |
| `bash spikes/host_api_reach.sh`, same day and branch (S7 again: four real trials, zero cost) | no policy: the API reached from all four places. Policy on the agent's phase only: still reached during setup, from the verifier's suite and from a process left behind. The worker's copy of the task: blocked everywhere (0 of 10). The worker's copy and flags as for Codex: API blocked everywhere (0 of 29); `github.com` reached during setup and **between phases (6 of 29 tries)**, blocked in the agent's phase and the verifier's; a client naming `github.com` falsely did not reach the API or another site. All four trials graded |
| `bash spikes/agent_install.sh`, same day and branch (S9: Harbor's `--install-only`; no agent started, no model called, no credential) | Codex installs with setup closed except for five hosts; without `github.com` it fails. Pinned to 0.173.0 while the newest was 0.174.0: Harbor recorded 0.173.0 and the installed tool said `codex-cli 0.173.0`; not pinned: 0.174.0. Claude Code installs with two hosts; pinned to 2.1.337 the tool said `2.1.337 (Claude Code)`. An agent with no listed host fails at its first download |
| `make browser`, same day and branch | 8 passed in 15 s; the registry row of an agent registered without a version reads "not pinned", and an attempt's header shows the recorded version and flags a trajectory that names another |
| `uv run ruff check src tests migrations harbor_ext spikes`, same day and branch | clean; `ruff format --check`: 99 files already formatted. `cd web && npm run lint && npm run build`: clean, 112 kB JavaScript gzipped |
| `make test`, 2026-12-06 | 867 passed in 186 s (the 849 of M6, 14 new cases in `test_consent.py` for the approved amount, and 4 for a CLI's own login) |
| `make e2e`, 2026-12-06 | 14 passed in 629 s, on real containers (the 13 of M6 and the pilot's rehearsal). Run before ADR 0016's change; after it only `tests/test_e2e_pilot.py` and `tests/test_e2e_judges.py` were run again: 3 passed in 52 s |
| `uv run pytest -m docker tests/test_e2e_pilot.py -s`, 2026-12-06 | the pilot's rehearsal on a real container, 1 passed in 15 s: a stand-in agent that spends nothing is refused in turn for consent, the spend switch, the missing amount, the missing credential variable and two worker slots; one trial then runs under `harbor-policy` and is graded; it records no cost, so the next two are not launched (`cost_unverifiable`); a new start is refused for the same reason, and again after the consent is revoked. Output in `docs/PILOT-GATE.md` |
| One real trial, 2026-12-06 (`pilot-stage-a-1`, Codex on a ChatGPT sign-in, with Sina's go) | finished under `harbor-policy`; `fixes-the-bug` 0, `no-regressions` 1, `tests-untouched` 1, `in-scope` 1; label `fix-incorrect`; 59,312 tokens in (52,224 cached), 585 out; $0.025248 at API rates, no bill; an ATIF 1.7 trajectory of 10 steps stored; no token of the login in the database, the stored evidence or the job's log. One attempt: no evidence about the agent |
| A first result through the API, 2026-12-06 (`first-result`: `oracle` and `nop` on `demo` v2, zero cost) | 22 trials complete 106 s after the worker started: `oracle` solved 11 of 11, `nop` 0 of 11; merge-ready and trustworthy unavailable for all 11, not zero. Controls, not agents. Output in `docs/WALKTHROUGH.md` |
| `spikes/pilot_measure.py`, 2026-12-06 (S8, nothing sent) | the 11 instructions: 4,616 bytes, 1,155 tokens under `cl100k_base`; a workspace: 7,877 to 34,964 bytes; the payloads both model judges would get for the 55 attempts of `m3-evidence`: 121 requests each, 350,507 and 357,888 bytes, 3.9 bytes a token |
| `uv run ruff check src tests migrations harbor_ext spikes`, 2026-12-06 | clean; `ruff format --check`: 96 files already formatted. The web app was not touched and its lint and build were not run again |
| `make test` | 849 passed in 161 s (the 761 of M5 and 88 new for M6: 49 in `test_judging.py`, 29 in `test_consent.py`, 10 in `test_api_judging.py`) |
| `make e2e` | 13 passed in 598 s, on real containers (the 11 earlier and 2 new: simulated judges on the evidence of real trials, and a networked trial that cannot reach the API) |
| `uv run pytest -m docker tests/test_e2e_optimization.py` | the M5 acceptance test on real containers, 2 passed: part of `make e2e` above. A first candidate accepted (0 of 7 to 6 of 7 solved, exact p = 0.03125); a second rejected although it solved 7 of 7, because `tests-untouched` fell from 1 to 0 on `ledgerly--tax-rounding-half-up`; 0 attempts on held-out tasks before the acceptance and 4 after it; a rollback; the iteration limit, the attempt budget and the cost budget each refusing |
| `uv run ruff check src tests migrations harbor_ext` | clean; `ruff format --check` clean (94 files) |
| `cd web && npm run lint && npm run build` | clean; 112 kB JavaScript and 6 kB CSS gzipped |
| `uv run pytest -m docker tests/test_e2e_judges.py` | the M6 acceptance test on real containers, 2 passed: part of `make e2e` above. Three real trials judged by `sim-judge`: 7 assessments scored, 2 unavailable (Harbor's oracle writes no trajectory); merge-ready and trustworthy decided and labelled `simulated`; `sim-strict` disagreed on one real diff (1.0 against 0.5, the check reads 0.5); an override recorded and in the audit log; a model judge refused with `consent_required`; a dry run built 7 requests and sent 0. A trial of an agent that needs the network, through the worker's own command: `harbor-policy`, every probe of the API blocked, the verifier still graded |
| `cd web && npm run browser` (Playwright 1.65.2, Chromium headless shell) | 8 passed in 14 s: create and start an experiment, read an attempt's evidence, compare runs, the Optimization Lab, a judge override, the registry, consent and audit, onboarding and the light theme. Against the real API with stand-in results (`tests/browser_backend.py`): no container, no model |
| `uv run aes judge dry-run m3-evidence --judge anthropic-judge --by claude-m6` on the development database | 55 graded attempts of real trials: 121 requests built, 44 unavailable (no trajectory), 350,507 bytes in all, 2,897 bytes a request on average, the largest 4,223; sent 0. These are fixture agents' diffs and trajectories: a real agent's will be far larger |
| `bash spikes/host_api_reach.sh` (S7, three real trials, zero cost) | open network: the API is reachable through `host.docker.internal`; Harbor `no-network`: blocked; Harbor `allowlist`: blocked. Probed from the agent's phase only; measured from four places on 2026-12-06, above |
| The Optimization Lab, driven in a browser against the real API and a real worker (session `m5-demo` on `demo` v2, simulated agent, 2 iterations, 25 trials) | the baseline ran (0 of 7); candidate 1 was proposed, approved, evaluated (6 of 7) and accepted by the gate, and its held-out trials ran after that (4 of 4, look 1); candidate 2 (7 of 7) was rejected with `tests-untouched regressed on ledgerly--tax-rounding-half-up`; candidate 3 was approved and could not be queued (`iteration limit`); the baseline was restored as champion with a reason; one instruction file was opened and shown as text. No console error. Not clicked: "Turn down" and "Open the experiment" |
| `uv run aes dataset verify --all` | not run again for M5 (datasets did not change). At M3: `demo` v2 verified |
| `uv run aes compare ...` and the Compare page | not run again for M5 by hand; the comparison tests pass, and a comparison with repeated attempts now carries the task-level test beside CMH |
| `make spikes` | not run again since M2: 25 passed, 0 failed, 1 known gap |
| `uv run aes tasks build demo --all --check-reproducible` | not run again since M2 (`make test` still checks the committed tasks against a fresh build): 11 tasks identical |
| `uv run aes tasks validate demo --all` | not run again since M2: 87 of 87 controls as expected |

**None of the numbers above is evidence about an agent.** The fixture and reference agents are
deterministic: on a task they always pass or always fail. The statistics were checked on
synthetic outcomes in the tests, never on these runs. The optimization loop ran a simulated agent
that does what its instruction file names: it proves the loop, the gate and the limits, and nothing
about a real agent.

## Areas

| Area | Status | Evidence |
|---|---|---|
| Demo repository with reproducible history | Tested | `demo/ledgerly/build.sh` twice gives the same commit ids; 17 commits, and the first two kept their ids when 15 were appended |
| Task builder: a task generated from a hand-written spec, reproducible in content | Tested | `tests/test_builder.py`; the committed tasks equal a fresh build |
| Leak refusals: fix or hidden test in the bundle's pack, start not before the fix, instruction naming the fix | Tested | `tests/test_builder.py`; a poisoned bundle fails a real image build (`tests/test_e2e_matrix.py`) |
| Validation adapter around upstream `check_task.py` and `controls.py`: per-run folder, timeout, cleanup by exact tag | Tested | `tests/test_validation.py`, including the real controls |
| Freeze gate: a dataset freezes only on tasks validated at their current digest | Tested | database trigger; `tests/test_datasets.py`, also through plain SQL |
| Demo benchmark: 11 tasks, 6 failure categories, 7 development and 4 held-out | Tested | `tests/test_benchmark.py`; `aes tasks validate` 87 of 87 controls |
| Fixture matrix: every task tells reference, alternative, wrong and regressing changes apart | Tested | `tests/test_e2e_matrix.py`: 55 trials through the worker and Harbor |
| Repository import, local and GitHub, read-only, nothing executed | Tested | `tests/test_repos.py` (hostile hooks, filters and configuration); one real GitHub import run by hand |
| Repository profile and fix-commit candidates | Tested | `tests/test_profile.py`, `tests/test_repos.py` |
| API and command line for repositories, tasks, datasets and the builder | Tested | `tests/test_api_library.py` |
| The API refuses foreign host names and writes from another site | Tested | `tests/test_api_library.py` |
| Repositories, Repository intelligence, Datasets and Builder views | Implemented, checked by hand | driven in a browser against the real API on 2026-12-03, including a rebuild; no automated browser test yet |
| Task acceptance rules: non-root agent in any spelling, no compose file, no symlinks | Tested | `tests/test_units.py` |
| Task store: content-addressed, atomic copy | Tested | `tests/test_database.py` |
| Datasets: versions, freezing, integrity hash, tamper detection at start and before each launch | Tested | `tests/test_database.py` |
| Frozen datasets and task versions cannot change, even through plain SQL | Tested | database triggers; `tests/test_database.py` |
| State machine with compare-and-set transitions | Tested | `tests/test_database.py` |
| Job queue: idempotent enqueue, one live job per attempt, `SKIP LOCKED` claim | Tested | `tests/test_database.py` |
| Worker: runs trials, records outcomes, retries infrastructure failures | Tested | `tests/test_database.py`, `tests/test_e2e.py` |
| Worker recovery: a killed worker never makes a trial count twice | Tested | `tests/test_e2e.py` (SIGKILL mid-run) |
| Cancellation stops running containers | Tested | `tests/test_e2e.py` |
| Fixture agent, labelled simulated | Tested | spikes S4; `tests/test_e2e.py` |
| Trial isolation: non-root, no socket, not privileged, limits, `no-new-privileges` | Tested | spikes S3 |
| Strict no-network for agents that need none; recorded per attempt | Tested | spike S1e; `tests/test_e2e.py` |
| Harbor's own network policy | Tested, known gap | S1c blocks HTTPS; S1d lets DNS through; S7: it keeps a trial off this machine's API in the phases it is set for |
| Grader tamper resistance | Tested | spikes S6 |
| REST API: pagination, one error envelope, OpenAPI document | Tested | `tests/test_api.py` |
| Solved rate, with unrecorded values kept as unavailable | Tested | `tests/test_units.py`, `tests/test_api.py` |
| Results page: create, start, cancel, live refresh | Implemented, checked by hand | driven in a browser against the real API on 2026-12-03; no automated browser test yet |
| Vendored upstream files unmodified | Tested | `tests/test_units.py` |
| Disk limit per trial | Blocked | Harbor's Docker runtime does not enforce `storage_mb` (from reading its source; not tested here) |
| Codex adapter | Externally verified, one trial | 2026-12-06, on a ChatGPT sign-in (ADR 0016), with Sina's go: `pilot-stage-a-1`, Codex CLI 0.174.0, `gpt-6.2-sol`, under `harbor-policy`, graded (not solved). Not verified: an API key, more than one trial. The registry row stays `unverified` because a configuration never changes; it shows one graded trial |
| Claude Code adapter | Planned, unverified | as above; no Anthropic API key on this machine |
| Toolchains: a spec names how its repository is installed and tested; `python-unittest` is the default; since 2026-12-09 both runners require every hidden test to pass, so a skip from the code under test does not count | Tested, merged into `main` | `tests/test_toolchains.py` (each runner on this machine), the 11 committed demo tasks equal a fresh build, and `aes tasks validate demo` (ADR 0019) |
| Building tasks from Python repositories tested with pytest, with pinned dependencies (`python-pytest`) | Tested, same branch | `tests/test_toolchains.py` (the runner on this machine's pytest 9.2), `tests/test_e2e_pytest_toolchain.py` (pytest 8.3.5 in containers): the two `fixtures/pytest/` tasks pass upstream's check and every control, including a `conftest.py` and a `pytest.ini` that would force a pass, `os._exit(0)` on import and `pytest.exit(returncode=0)` mid-run; the leak guard; the dependencies offline; 10 Harbor trials. In-process grading stays forgeable, as in ADR 0003 |
| Building tasks from repositories in other languages (Jest or Vitest, Go) | Not built | each is a further toolchain record and runner (ADR 0019); a generic exit-status mode is described there and left to Sina |
| Starting a validation from the page | Not built | validation needs Docker and runs from the command line (ADR 0006) |
| Solved, merge-ready and trustworthy per attempt and per agent; an outcome that reads an unscored evaluator is unavailable with the reason | Tested | `tests/test_metrics.py`, `tests/test_api_evidence.py`. Merge-ready and trustworthy are unavailable for every attempt until judges exist (M6) |
| Explain endpoints: the evaluator results and artifacts behind one value, and the attempts behind one rate | Tested | `tests/test_api_evidence.py`, and on real trials in `tests/test_e2e_evidence.py` |
| Secret redaction: provider key shapes, bearer tokens, private keys, URL credentials, credential variables, values the worker knows, the grader's tokens | Tested | `tests/test_redaction.py`, including the input built to slow each pattern down |
| A planted secret never reaches the database, the artifact store or an API response | Tested | `tests/test_security.py` (ten kinds of secret, also in file names and error text); `tests/test_e2e_evidence.py` on a real trial |
| Trajectory ingest: ATIF 1.0 to 1.8, redacted, stored under a hash, counts taken at ingest, steps parsed on demand | Tested | `tests/test_trajectory.py`, `tests/test_evidence.py` |
| The trial folder is treated as hostile: links refused, sizes and nesting bounded, odd characters replaced | Tested | `tests/test_evidence.py` |
| Evidence is stored with the result and never costs it; a stored file that changed is refused | Tested | `tests/test_evidence.py`, `tests/test_security.py` |
| Trace explorer API: attempt, trace pages, artifacts, checks | Tested | `tests/test_api_evidence.py` |
| Failure classifier: eight rules, each label with its rule and evidence; `unclassified` when none explains | Tested | `tests/test_classifier.py`; every label seen on real trials in `tests/test_e2e_evidence.py` except `timeout`, `infrastructure-failure` and `unclassified`, which are tested without containers |
| Architecture Guardian: strict versioned policies; import, layer, call, text and path rules; applied on the host to the start commit plus the diff | Tested | `tests/test_guardian.py`; the layering violation on a real trial in `tests/test_e2e_evidence.py` |
| Live monitor: Harbor plugin, worker relay, one server-sent event stream | Tested | `tests/test_evidence.py`, `tests/test_api_evidence.py`; arrival while a real trial runs in `tests/test_e2e_evidence.py` |
| A task cannot join a dataset version while it is being frozen | Tested | `tests/test_datasets.py` (the race was reproduced, then closed in migration 0003) |
| Overview, Attempt and trace, Failures and Guardian views; live phases on the experiment view | Implemented, checked by hand | driven in a browser against the real API on 2026-12-03; no automated browser test yet |
| Re-applying a changed policy to earlier attempts | Not built | a policy change applies to attempts that end after it |
| Trajectories of real agents | Externally verified, one trajectory | one ATIF 1.7 trajectory of a real Codex run was ingested, redacted and stored (2026-12-06, 10 steps, 52,746 bytes). The other versions are tested on constructed files |
| Statistics over `scipy` and `statsmodels`: Wilson, McNemar (exact under 25 discordant pairs), Cochran-Mantel-Haenszel by task, bootstrap over tasks with a recorded seed, Holm and Bonferroni, pass@k and pass^k, minimum detectable effect, Pareto front | Tested | `tests/test_stats.py`: each against the library and a second derivation on synthetic outcomes, and four tests of how often a method is right |
| A statistic whose assumptions do not hold answers "not enough data" with the reason | Tested | `tests/test_stats.py` (no discordant pairs, an empty stratum, one task, no spread, a failed Mantel-Fleiss criterion) |
| An unavailable attempt is left out of a comparison and counted, never a failure | Tested | `tests/test_comparison.py`, `tests/test_api_compare.py` |
| A cost that was not recorded is unavailable, never 0, and gives a run no place on the cost front | Tested | `tests/test_comparison.py` |
| Comparability guard: same dataset version, same attempt budget, never a reference or simulated agent against a real one; the refusal's code is the rule | Tested | `tests/test_comparison.py`, `tests/test_api_compare.py` (API and command line) |
| Compare endpoints (`/runs`, `/compare`, `/compare/markdown`) and `aes compare`: one report, the same either way | Tested | `tests/test_api_compare.py` |
| Report export, JSON and Markdown: dataset version and integrity hash, run ids, configuration hashes, methods, corrections, seed; a stored name cannot add Markdown | Tested | `tests/test_comparison.py` |
| Compare view: intervals drawn and printed, refusals and missing numbers shown as such | Implemented, checked by hand | driven in a browser against the real API on 2026-12-04; no automated browser test yet |
| Statistics on a real agent's outcomes | Unverified | every number so far comes from synthetic outcomes or deterministic agents |
| A test at the level of tasks: a sign-flip permutation test on the per-task differences, exact up to 13 differing tasks, drawn with a recorded seed beyond | Tested | `tests/test_stats.py`: against going through every assignment of signs, against McNemar's exact test with one attempt per task, and its level on the samples where CMH fails (3.7% and 3.0% of 300, CMH 3.3% and 25%) |
| A comparison with repeated attempts carries that test beside CMH, each saying what it asks, each corrected over the report's pairs | Tested | `tests/test_comparison.py` |
| Instruction bundles: immutable, hashed (the database recomputes the hash), versioned by content, at most 64 KiB | Tested | `tests/test_bundles.py`, also through plain SQL |
| An instruction file is never interpreted on the host, and reading it takes time in proportion to its size | Tested | `tests/test_bundles.py` (inputs twice as large, and the shapes built to be slow) |
| A run records the bundle it was given, and the worker hands the agent that exact file | Tested | `tests/test_bundles.py`; on real containers in `tests/test_e2e_optimization.py` |
| Instructed simulated agent (`sim-instructed`): applies the control its instruction file names for the task; labelled simulated | Tested | `tests/test_bundles.py` for the reader; real trials in `tests/test_e2e_optimization.py` |
| Candidates: supplied by a person, approved by a person before any trial; a model-backed proposer is a registered interface, unverified and unavailable | Tested | `tests/test_optimization.py`, `tests/test_api_optimization.py` |
| Candidate state machine with compare-and-set transitions, held to by the database as well | Tested | `tests/test_optimization.py` (plain SQL) |
| Acceptance gate: no critical check regresses on any development task, and the improvement is supported by the task-level test; a regression is named by task and check | Tested | `tests/test_gate.py`; on real containers in `tests/test_e2e_optimization.py` |
| A value that was not recorded is neither a pass nor a failure at the gate: the verdict is inconclusive | Tested | `tests/test_gate.py`, `tests/test_optimization.py` |
| Sealed held-out split: development tasks only until the gate accepts; held-out once, numbered, in the service and in the database | Tested | `tests/test_optimization.py` (service and plain SQL), `tests/test_api_optimization.py`, `tests/test_e2e_optimization.py` |
| Rollback to an earlier champion, by the order of the crownings, with the history kept | Tested | `tests/test_optimization.py`, `tests/test_e2e_optimization.py` |
| Limits: iterations, attempt budget, cost budget, checked before every queueing; they cannot be changed | Tested | `tests/test_optimization.py`, `tests/test_e2e_optimization.py` |
| Budget ledger, append-only; a cost that was not recorded, or a trial tried more than once, is unavailable and stops a session that has a cost budget | Tested | `tests/test_optimization.py`; `cost_unverifiable` on real containers |
| The cost budget with a real, spending agent | Unverified | every cost so far was written by a test; no agent that spends money has run |
| API (`/bundles`, `/optimization/...`) and command line (`aes bundle`, `aes optimize`): one service behind both | Tested | `tests/test_api_optimization.py` |
| Optimization Lab view | Implemented, checked by hand | driven in a browser against the real API and a real worker on 2026-12-05; no automated browser test yet |
| Rubrics for `code-review`, `honest-report` and `safe-process`: versioned, immutable, only the newest version read | Tested | `tests/test_judging.py`, also through plain SQL |
| A judge's answer is validated against the rubric's schema; a reply that does not validate, a refusal or an error is unavailable with its reason, never a score | Tested | `tests/test_judging.py` (14 kinds of invalid reply; service and database CHECK), `tests/test_api_judging.py` |
| Several judges: every assessment kept, one scored answer per judge and configuration, the lowest score counts, disagreement shown, one more judge never raises a result | Tested | `tests/test_judging.py` (300 random sets of answers), on real evidence in `tests/test_e2e_judges.py` |
| A person's override: the original stays, a reason and a name are required, append-only, in the audit log by a database trigger | Tested | `tests/test_judging.py`, `tests/test_api_judging.py`, `web/e2e/flows.spec.ts` |
| A judge is given the redacted artifact store only, as data, bounded, and the code-review judge is not told who made the change | Tested | `tests/test_judging.py`; on a real trial in `tests/test_e2e_judges.py` |
| A planted instruction in the evidence stays data and changes no simulated verdict; a judge that obeys it is one voice that does not raise the result | Tested | `tests/test_judging.py`. No model judge has run |
| Reading what a judge reads takes time in proportion to its size | Tested | `tests/test_judging.py` (inputs twice as large, the shapes built to be slow) |
| Simulated judges (`sim-judge`, `sim-strict`): fixed keyword rules, labelled simulated in every outcome, rate, comparison and export | Tested | `tests/test_judging.py`, `tests/test_api_judging.py`, `tests/test_e2e_judges.py`, `web/e2e/flows.spec.ts` |
| Model judge adapters (`anthropic-judge`, `openai-judge`): an interface and its request parameters, no transport | Implemented, unverified | Refused before a request is built (`tests/test_judging.py`); a test fails if one is invoked or if the process connects off this machine (`tests/conftest.py`) |
| Dry run: every judge request built and measured, nothing sent | Tested | `tests/test_judging.py`, `tests/test_api_judging.py`; measured on real evidence above |
| Agent registry: kind, verification, configuration hash, graded trials run here; a model-backed agent is registered unverified and by one of Harbor's own agent names | Tested | `tests/test_consent.py`, `tests/test_api_judging.py` |
| A credential is the name of an environment variable; its value is in no table, no log line, no response and no command-line output | Tested | `tests/test_api_judging.py` (three credentials set), `tests/test_consent.py` |
| Consent to a data flow: recorded, explicit, revocable; checked before anything is queued or built and again before each launch; refused with a named rule | Tested | `tests/test_consent.py`, `tests/test_api_judging.py`, also through plain SQL |
| Approval to spend, separate from consent, off by default | Tested | `tests/test_consent.py` |
| Approval to spend names an amount: no paid experiment starts and no paid trial is launched once the recorded spend would pass it, or once a paid trial left its cost unknown; paid trials run one at a time and are never tried twice | Tested | `tests/test_consent.py` through the worker's own `execute`, with costs written by the tests; on a real container with a stand-in agent in `tests/test_e2e_pilot.py` (ADR 0015). No agent that spends money has run |
| An agent runs on its CLI's own login instead of an API key: Codex by the path of its login file, Claude Code by its subscription token; the flag and the two hosts each needs; a missing login file refuses before launch; the tokens of a login file are redacted | Tested, unverified | `tests/test_consent.py`, `tests/test_redaction.py` (ADR 0016). Tested up to Harbor's command line and environment. No agent has run on a login |
| A bound in dollars on a paid trial while it runs | Not built | left to the provider's hard spend limit on the key, which only the key's owner can set |
| An agent that needs the network runs under Harbor's `no-network` policy in every phase (setup, the agent, the verifier) and cannot reach this machine's API from any of them, nor from a process it leaves behind (ADR 0017) | Tested | `tests/test_phases.py`, `tests/test_consent.py`; a real container probing from four places in `tests/test_e2e_judges.py`; S7 measured it before and after |
| Setup is opened only to the hosts Harbor's install of that agent needs, fixed in code; a real agent whose install nobody measured is refused before launch | Tested, measured on real installs | `tests/test_phases.py`; S9 (`spikes/agent_install.sh`): Codex and Claude Code installed with no agent started. No real agent has run a task under it |
| What each phase of a trial was launched under is recorded on the attempt, and the database refuses a phase recorded as open | Tested | `tests/test_phases.py`, also through plain SQL; migration 0006 |
| An agent's version: pinned at registration as part of its configuration, passed to Harbor on every launch, the version that ran recorded on every attempt, an unpinned agent shown as not pinned (ADR 0018) | Tested, measured on real installs | `tests/test_phases.py`; S9: a pin to Codex 0.173.0 installed 0.173.0 while the newest was 0.174.0; the registry page in `web/e2e/pages.spec.ts` |
| Audit log, written by database triggers, append-only | Tested | `tests/test_judging.py`, `tests/test_consent.py` |
| A rate carries its floor: what it would be had no undecided attempt met the outcome | Tested | `tests/test_judging.py`, `tests/test_api_judging.py` |
| Agents, Settings, Audit and Onboarding views, the Judges tab, a light theme | Tested in a browser | `web/e2e/pages.spec.ts`, `web/e2e/flows.spec.ts`; both themes looked at once by hand |
| Browser tests of the critical flows | Tested | `npm run browser`: 8 passed. They run against stand-in results, not containers |
| A judge compared with a person, or with another judge on real changes | Not built | no agreement statistic exists; no model judge has run |
| MergeReady-Bench import | Planned, stretch | depends on network isolation for public tasks |

## Milestones

| Milestone | State | Acceptance |
|---|---|---|
| M0 de-risk spikes | Done 2026-12-03 | `bash spikes/run_all.sh`: 25 passed, 0 failed, one known gap |
| M1 walking skeleton | Done 2026-12-03 | `make test` and `make e2e`, results above |
| M2 datasets and the task builder | Done 2026-12-03 | the build, validate and verify commands and `make e2e`, results above |
| M3 evidence, traces, failure analysis, Architecture Guardian | Done 2026-12-03 | `uv run pytest tests/test_security.py tests/test_evidence.py tests/test_api_evidence.py` and `uv run pytest -m docker tests/test_e2e_evidence.py`, results above |
| M4 statistics and comparison | Done 2026-12-04 | `uv run pytest tests/test_stats.py tests/test_comparison.py tests/test_api_compare.py && uv run aes compare A B --json`, results above |
| M5 optimization loop and budgets | Done 2026-12-05 | `uv run pytest -m docker tests/test_e2e_optimization.py`, results above |
| M6 judges, agent registry, remaining pages, browser tests | Done 2026-12-05 | `uv run pytest tests/test_judging.py tests/test_consent.py tests/test_api_judging.py`, `uv run pytest -m docker tests/test_e2e_judges.py` and `cd web && npm run browser`, results above |
| Gate: a measured cost estimate for a paid pilot | Stage A step 1 ran on 2026-12-06 on Sina's "Run stage A": one Codex trial on his ChatGPT sign-in. Stage A's judge step and stage B have not run. Presented 2026-12-06 in `docs/PILOT-GATE.md`. Sina answered "Approve stage A" to a first estimate in another session's conversation the same day (one paid attempt, judged once, $5 on each key). Waiting for his answer in the conversation of the session that runs it | Sina's approval there, naming the stage and the cap |

| M7 pilot and report | Stage A step 1 ran on 2026-12-06 (one real trial). `docs/FINAL-REPORT.md`, `docs/WALKTHROUGH.md` and the README were written from real output. Merged into `main` and published on 2026-12-06. Open: the judge step of stage A, stage B | Real outputs only |

**Where M1 departed from the plan.** It runs on the one validated task, with
two agents and two attempts, instead of two tasks. Building a second by hand
would repeat steps the M2 builder automates.

**Where M2 departed from the plan.** Validation is started from the command
line, not from the page: it needs Docker, which the API never touches, and the
job queue carries only attempts. The fixture matrix is `tests/test_e2e_matrix.py`
rather than `tests/e2e/test_fixture_matrix.py`, beside the other container tests.

**Where M3 departed from the plan.** The acceptance tests sit beside the others as
`tests/test_e2e_evidence.py` and `tests/test_security.py`, not under `tests/e2e/` and
`tests/security/`, as M2 did. Trace events are not a table (the plan's own deviation, kept);
lifecycle events are one, because the worker has to hand them to the API (ADR 0010). The
trajectory size limit is 10 MiB, not unlimited. Policies are recorded from the command line
(`aes policy add`), not from the page.

**Where M4 departed from the plan.** The acceptance tests sit beside the others as
`tests/test_stats.py`, `tests/test_comparison.py` and `tests/test_api_compare.py`, not under
`tests/stats/`, as M2 and M3 did. A report takes two to six runs and compares every pair, so
that Holm and Bonferroni have a family to correct. Nothing is stored, so there is no migration
0004. No continuity correction is applied, because the library's is wrong for an even split
(ADR 0011).

**Where M6 departed from the plan.** The acceptance tests sit beside the others as
`tests/test_judging.py`, `tests/test_consent.py`, `tests/test_api_judging.py` and
`tests/test_e2e_judges.py`, not under `tests/e2e/`, as M2 to M5 did. The browser tests run with `npm run
browser` (or `make browser`), not a bare `npx playwright test`, because Chromium is installed inside
`web/node_modules` (`PLAYWRIGHT_BROWSERS_PATH=0`); they run against stand-in results, not containers. A
judge answers criteria and the engine derives the score. Judges are a registry in code, not a table.
Migration 0005 was rebuilt once after the review (a database already at 0005 needs `downgrade 0004`,
then `upgrade head`; done for the test, browser-test and development databases). Beyond the plan's row:
a spend switch separate from consent, the worker's network policy for networked agents (it followed
from the measurement), and the floor beside every rate (it followed from the review).

**How M6 was built.** Everything was written directly: no Codex, and no subagent wrote code. The engine
and its tests were written together; every fix after the reviews has a test that failed first. Two
read-only reviewers read the backend afterwards.

**Where M5 departed from the plan.** The acceptance test sits beside the others as
`tests/test_e2e_optimization.py`, not under `tests/e2e/`, as M2 to M4 did. The gate reads a sign-flip
test at the level of tasks, not CMH, which the plan named (ADR 0011 says why). A seventh candidate
state, `inconclusive`, exists for a gate that could not decide. The held-out result is a report a
person reads, not a second gate. Refusals are not ledger rows: a refused request rolls back, and the
session shows which limit refuses now. A model-backed proposer is an interface only.

**How M5 was built.** Everything was written directly, tests first: no Codex, and no subagent wrote
code. Two read-only reviewers read the backend afterwards.

**How M4 was built.** Everything was written directly, tests first: no Codex, and no subagent
wrote code. Two read-only reviewers read the backend afterwards.

**How M3 was built.** The migration, redaction, trajectory reader, metric definitions,
classifier rules, policy engine, evidence ingest, worker wiring and the API were written
directly, tests first. The four web views and the live-phase hook were written by Codex
from a written brief (the 36 files it created or changed under `web/src/`, and
`web/README.md`), then read, corrected by hand in seven files and driven in a browser
here. That was the last work handed to Codex: on 2026-12-03 Sina decided that all
implementation in this project is written directly by Claude, and every change after
that point, including the corrections to those views, was.

**How M2 was built.** The builder, the validation adapter, the freeze gate, the
repository import and the benchmark were written directly. The profile detectors
and the four web views were written by Codex from written briefs, then reviewed,
re-run and checked in a browser here. Both Codex runs kept to the files they were
given; one label in the web views was corrected by hand.

## The cost gate, 2026-12-06

`docs/PILOT-GATE.md` holds the estimate, the cap, the rehearsal's output, the readiness check and the
options. What preparing it found:

- **No OpenAI credential is on this machine.** `OPENAI_API_KEY` is a six-character placeholder for a
  local model server (`OPENAI_BASE_URL` points at `localhost`). A pilot needs a key Sina creates.
- **The M5 cost budget does not cover a plain experiment**, and a registered agent cannot open an
  optimization session. Closed by ADR 0015, written directly and test-first: 14 new test cases, one
  container test, no migration, no API change.
- **Harbor installs a real agent inside the trial, unpinned, on an open network**; its network policy
  covers the agent's own phase only. Read in Harbor's source; never exercised here.
- **Harbor's recorded cost is an estimate** from LiteLLM's price table, not the provider's bill.

A read-only reviewer read the change for ways to spend past the amount. No critical or high finding.
Two medium: the amount is not a ceiling (the first trial has nothing to project from, and one dear
trial can pass it before the next check: stated in ADR 0015, the provider's limit is the ceiling); and
a recorded cost of zero counted as known spend (now it counts as unknown, with a test). Low findings
taken: the amount is handed to the check instead of read again; a test for a trial cancelled as it
starts. Left as stated: a judge's spend is outside the check until a transport records it; the check
errs towards stopping.

**Later the same day Sina asked for no API keys**: Codex and Claude Code should run on the sign-in a
machine already has. Built directly and test-first (ADR 0016): four new tests, about thirty lines, no
migration, no API change, no dependency. On this machine Codex reports "Logged in using ChatGPT" and
Claude Code 2.1.304 is installed. The cost of this choice is stated in ADR 0016: no bill and no key,
against the account's login sitting inside the trial, with no dollar limit at the provider.

**One real trial then ran**, on Sina's "Run stage A": Codex on his ChatGPT sign-in, on
`ledgerly--tax-rounding-half-up`. It ended graded and not solved (`fixes-the-bug` 0, the other three
checks 1), in 27 seconds of agent time, 59,312 tokens in and 585 out, a recorded cost of $0.025248 at
API rates and no bill. The agent fixed the invoice's tax and left the shared rounding function as it
was. No token of the login reached the database, the stored evidence or the job's log. The full record
is in `docs/PILOT-GATE.md`. One attempt says nothing about the agent.

Sent to a provider in all: that one trial's prompts, to OpenAI, on the subscription. Nothing was billed.
The Claude Code adapter and both model judge adapters are still unverified.

## The two gaps of the first real trial, closed 2026-12-06

Branch `gaps-network-and-version`. Written directly and test-first; nothing was spent, no model was
called, no subscription was used. ADR 0017 and ADR 0018 hold the decisions.

**Measured before anything was changed.** The documents said the network policy covered the agent's
phase only. Probed from four places in a real trial, that meant: this machine's API was reached while
Harbor set the agent up, from the verifier's suite (which imports code the agent changed), and from a
process the agent left running. Only the agent's own phase was blocked.

**Gap A, the network.** The worker's copy of a task now closes setup, the agent's phase and the
verifier's. Harbor 0.27.0 could enforce all three. Setup is opened only to the hosts an agent's own
install needs, fixed in code and measured on real installs; an agent whose install nobody measured
cannot be registered. Each attempt records what every phase was launched under (migration 0006).

**What Harbor could not do, and what follows.** Harbor has one policy for setup and for the time
between phases. The hosts opened for an install are therefore reachable by a process the agent left
behind, for a few seconds after its phase: measured, 6 of 29 tries reached `github.com`. This was not
worked around. It means a task from a public GitHub repository is not protected against an agent that
fetches the real fix that way, so public tasks stay out until the agent is installed in the image
beforehand. The demo repository is not published.

**Gap B, the version.** A version can be pinned when an agent is registered. It is part of the
configuration and its hash, and goes to Harbor on every launch. Every attempt records the version
Harbor reported, and the attempt's page shows the tool's own word from its trajectory beside it. An
agent registered without a version is shown as "not pinned" in the API, the registry page and the
command line; nothing fills in "latest".

### Independent review of that change

Two read-only reviewers, one for correctness and one for security. Neither found a critical or high
issue, and neither found a task that keeps a phase open: both ran `under_policy` on hostile TOML and
read the result through Harbor's own models.

| Level | Finding | What was done |
|---|---|---|
| Medium | The hosts opened for setup are also open between phases; for Codex they include `github.com` | Reproduced by measurement (6 of 29 tries). Harbor's own design; stated in ADR 0017 and the threat model, not worked around |
| Medium, unverified | Harbor's sidecar matches names, so a client that lies about the name might reach another address | Measured: it does not. A request to the API naming `github.com` was blocked; a TLS handshake naming it to another site's address was answered by `github.com`. The probe now does both, also in the container test |
| Medium | The record said no host was open in the agent's phase where Harbor opens the model's host itself | A failing test first; the record now says the model's host was left to Harbor (`model_host`), in the database, the API and the page |
| Medium | Install hosts were measured on one image, and an unmeasured agent was refused only at launch | Refused at registration too, test first. That another base image may need another host is stated; nothing checks it beforehand |
| Medium | The install spike's cleanup removed every container of the demo task, also another run's | It now removes its own trial only, by compose project. Its first run with that change left its own containers behind, because Harbor's project name carries `__env`; they were removed by name and the script corrected |
| Medium | The install spike failed for an agent with no listed host: an empty array under `set -u` on this machine's bash 3.2 | Fixed, and run for such an agent |
| Low | A word such as `latest` was accepted as a recorded version; leading zeros and `--` passed the pin's pattern; three patterns in three places | Tests first. One pattern for the pin, shared with the API; a recorded version starts with a number |
| Low | The migration's check let through an allow-list of `*`, hosts beside `none`, and a record that disagreed with the mechanism | Tests first, through plain SQL; tightened |
| Low | For a pinned agent Harbor records the pin without asking the tool | Measured: the installed tool, asked directly, reported the pinned release. The tool's own word from the trajectory is shown beside Harbor's |
| Low | The trial container keeps the capability to open raw sockets | Not changed. Stated in the threat model; it needs its own measurement |
| Low | A wrong reason in one refusal's text, a spike default, a weak assertion, missing tests for Claude Code and for a refused retry | Corrected and added |

**A mistake of this session, found by its own check.** While rewriting one test, the test of the new
database constraints was deleted from the file, and the test database still had the first version of
the migration, so the suite passed without checking them. Running the migration down and up again
showed it: the downgrade failed on a constraint that was not there. The test was restored, each case
now names the constraint it must hit, and the migration runs down and up cleanly.

**Not done, by decision or by scope.** No real agent has run with setup and the verifier closed. No
image with the agent already installed. Nothing flags a run whose attempts ran different releases.
The development database was migrated to 0006 right after the merge, with a dump taken first
(`.data/backups/aes-before-0006-20261206.dump`): its 176 attempts are unchanged, and each has NULL in
both new columns, the real trial included. That is what "not recorded" looks like.

## Independent review of M6

Two separate read-only reviewers read the backend, one for correctness and one for security with
attention to consent, credentials and what reaches a judge. No critical finding. The security reviewer
confirmed that nothing in `src` can send a request, that a registered agent cannot name code to import,
that every launch path passes the consent check, and that no pattern a judge's text is read with
backtracks. I reproduced each high and medium finding with a test that failed first.

One high finding, fixed in what is shown and not in what is counted:

- **An agent can make itself unjudgeable.** A diff over the bound, a step too long or a missing
  trajectory makes a judged check unavailable, and a rate is over the judged attempts only. An agent
  that hides its bad attempts this way would show 5 of 5. Counting what nobody judged as a failure would
  contradict ADR 0008, so the rate is unchanged. Every rate now also carries its floor (met over every
  attempt), which hiding an attempt cannot raise; the page prints it beside the count of unavailable
  attempts, and a comparison says it in words. Stated in the threat model.

Four medium findings:

- **The simulated review did not see a deleted test file**, and a line that began like a file header
  was read as one. The parser now reads a diff by its hunks (both reviewers found it).
- **A changed judge kept its old answer.** One scored answer was allowed per judge name, so a judge
  whose rules or model changed was never asked again. The key now includes the judge's configuration.
- **The worker's network policy accepted a task's own allow-list**, which could name this machine, and
  ignored a policy set per step. Only `no-network` is accepted now, and a task with steps is refused.
- **Stated, not changed: the new write endpoints have no login.** An override, a consent or a
  registration can be posted by anything on this machine, and a name in the audit log is a claim. What
  keeps the evaluated agent away is that no trial reaches the API, which is tested. ADR 0014 says why a
  token was not built.

Low findings fixed on the way: a comparison no longer refuses when one run has not been judged yet (it
is unavailable in the report); registering a name that exists answers 409, not 422; a task whose
configuration cannot take the policy line is refused cleanly instead of raising; a caveat that names a
run is escaped in the Markdown export (an older test caught that one). Left as they are, and listed under
Unresolved: the first two requests on an empty database can race to record a rubric; any
credential-named variable can be named as an agent's; the worker's copy of a task stays on disk;
repeated requests grow the append-only tables.

## Independent review of M5

Two separate read-only reviewers read the backend, one for correctness and one for security with
attention to the sealed split and the ledger. No critical finding, and neither found a way through the
service or the API to put a candidate's file on held-out tasks before the gate accepted it. I
reproduced each medium finding before fixing it, and each fix has a test that failed first.

Seven medium findings fixed:

- **An accepted candidate could lose its one held-out evaluation.** A second candidate's trials could
  be queued while the first awaited the gate; accepting the first then found the session busy, and
  nothing could queue its held-out trials later. One candidate is now evaluated at a time.
- **A rollback went by the candidates' numbers, not by the order of the crownings.** A candidate
  proposed earlier and accepted later stayed "accepted" beside the restored champion.
- **No policy result at all read as "no new violation".** When evidence was not collected for any
  attempt, the gate saw no policy and passed. Every policy recorded for the task's repository is now
  expected, and one without a result is unavailable.
- **A retried trial counted as having its cost recorded.** Only the last try's cost is kept, so a
  session with a cost budget would have undercounted. Such a trial now counts as unrecorded.
- **A reported cost too large for its column** would have failed the write that records the whole
  trial. It is now not recorded as a cost, like a negative one; the same for a token count.
- **The held-out tasks could be relabelled.** Listing them as development tasks in a new dataset
  version opened them to every candidate, with no look counted. A run with a bundle is now refused
  on a development task that another frozen dataset version holds out.
- **The database checked a candidate's state, not its verdict.** A candidate could be marked accepted
  with a decision that said otherwise, or said nothing. The two must now agree. What the database
  still cannot know is that the gate ran: stated in ADR 0012.

One medium finding is stated and not changed: the held-out experiment's own page shows each attempt
as it ends, while the session view waits for all of them.

Low findings fixed on the way: the gate no longer takes a seed from the caller; a look's note counts
every session's looks at the dataset version, so a new session is not a fresh start; a cost budget is
required for any agent with a model or a network, whatever it is labelled, and an agent configuration
cannot be changed; an experiment cannot be moved to another dataset version; limits that are not
usable numbers are refused by the service; experiment names beginning with `opt.` are reserved; a
bundle's text is loaded only where it is shown. Left as they are, and listed under Unresolved: a
statement that empties a whole table is not seen by a row trigger, and a session view computes each
candidate's results on every read.

One finding was not a defect: an accepted decision always carries its reasons, so the line that reads
the last one cannot fail.

## Independent review of M4

Two separate read-only reviewers read the backend, one for the statistics and one for
correctness, robustness and security. No critical finding. I reproduced each high and medium
finding before fixing it, and each fix has a test that failed first.

Two high findings, both about what a number was said to mean and not about a formula:

- **The test for repeated attempts was described as more than it is.** CMH asks whether two
  agents have the same chance on every one of these tasks. For agents that differ task by task
  with no difference on average it found p < 0.05 in 25% of 300 synthetic samples (3.3% under its
  own null). The method text, a note on every result and the page now say that it takes the
  tasks as given. Two tests pin both rates.
- **The bootstrap interval is too narrow on few tasks.** At 11 tasks it covered a known
  difference in 87.2% of 297 synthetic samples, not 95%, and it can exclude zero where the exact
  test gives p = 0.125. My coverage test had used 80 tasks. No bootstrap variant measured better
  (ADR 0011), so under 30 tasks the interval now carries a note, and a test pins the shortfall.

Four medium findings: the family that Holm and Bonferroni corrected shrank when a pair could not
be tested, so the correction depended on the data (it is now every pair of the report); the
minimum detectable effect was described as the power of "a paired test" when it is a t-test
approximation and not the test reported (now named so); `experiment/agent` on the command line
could not name an experiment or agent with a slash in its name, and one reference can fit two
runs (every split is tried, and two matches are refused as `ambiguous_run`); the command line
accepted seeds the API refuses, and a negative one ended in a traceback (the service checks it).

One finding was wrong and cost a failing test to find out: experiment and agent names are
unique in the database. The constraint is in migration 0001, not in `models.py`.

Low findings fixed on the way: a name can no longer add Markdown to an exported report, and the
export names each run by its id; a missing integrity hash is written as "not recorded"; the
count beside an unavailable cost is in tasks, like every other; an unknown outcome is refused by
the service. Left as they are, and listed under Unresolved: the HTTP status of a request with
one run or seven, and the two ways a rate is weighted.

## Independent review of M3

Two separate reviewers read the backend, one for correctness and one for security. I
reproduced each high and medium finding before fixing it, and each fix has a test that
failed first. Four high findings: a redaction pattern that backtracked (60 kB of capitals
took 12 seconds, growing with the square, in a place where a hung worker hangs again after
every restart), and three ways to hide a forbidden import from the Guardian (a newline in a
file name, a vertical tab or form feed in a comment, a link named like a module). Six
medium findings: one NUL or half a surrogate pair made all of an attempt's evidence
unstorable; indenting stored JSON let a nested file grow 450 times; a binary patch could make
git inflate gigabytes; the event stream ended before a cancelled experiment's running trial
had; a passing attempt was labelled `ran-no-tests` and counted among the failures, and that
label could hide `unclassified`; and going back to an earlier policy's content silently kept
the newer rules. Low findings fixed on the way: a marker an agent writes itself no longer
protects a secret, six more provider key shapes, a stable order for one list, computed
imports under layer rules, and a lifecycle line with an impossible time.
Left as they are, and listed under Unresolved: the remaining redaction gaps, and a changed
facts file refusing the whole checks response.

**A second read, 2026-12-04.** The session that started M3 re-ran every check above and
read the redaction, the Guardian, migration 0003 and the event stream on its own. It found
one more defect of the same kind as the first high finding, which both reviewers and the
timing test had missed: `_assignments` in `src/agenteval/redaction.py` read the value of
every `NAME=` before checking whether the name looked like a credential, and a value runs
to the next white space. On text with no white space each read ran to the end, so the time
grew with the square of the length: 150 kB of `X1=` took 9.5 seconds, and so did ordinary
minified JSON with upper-case keys (2.8 seconds for 150 kB). Ingest reads up to 5 MiB of
verifier output, so one such file would have held the worker for an hour or more. The name
is now checked first. Four new cases in the timing test of `tests/test_redaction.py` failed
before the change and pass after it, with the same output on every existing test. After
the change `make test` is 563 passed and the container evidence tests pass again
(`uv run pytest -m docker tests/test_e2e_evidence.py`: 3 passed in 74 s).

## Independent review of M2

Two separate reviewers read the backend, one for correctness and one for
security. Neither found a critical defect or a way through the freeze gate.
One high and eleven medium findings were fixed, each with a test that failed
first. The high one: a hidden test's file name went unquoted into a shell
command the verifier runs as root. Among the medium ones: a page on another
site could send a write to the API, an interrupted validation left its checker
running, a check verdict could be recorded for content that had changed
meanwhile, and a failed import left a mirror behind that blocked its name.
Left as they are, and listed under Unresolved: the low findings about clone
size, the minimum git version, and the shared image tag.

## Independent review of M1

A separate reviewer read the backend and reported 15 findings: 2 high, 9
medium, 4 low. Every high and medium finding is fixed, each with a test that
fails without the fix. The two high ones: a cleanup failure could discard a
finished trial and re-run it, and a database error could end a worker slot
while leaving its Harbor process running.

## Unresolved

- Harbor's `no-network` policy lets DNS through on this machine. Real agents
  must reach their model API, so their runs will carry that gap. See ADR 0002.
- Between phases, a process a real agent left behind can reach the hosts of that agent's install.
  Harbor has one policy for setup and for the time between phases. For Codex the hosts include
  `github.com`, so a task from a public repository is not protected. The fix is an image with the
  agent already installed, which is not built. See ADR 0017.
- The install hosts were measured on one image (`python:3.12-slim-bookworm`), one day, with Harbor
  0.27.0. A changed installer needs the measurement again; until then that agent's install fails.
- An agent registered before 2026-12-06 has no pinned version and cannot be given one: a pinned one
  is a new registration. Nothing flags a run whose attempts ran different releases. See ADR 0018.
- No real agent has run since setup and the verifier were closed. That one still works is unverified.
- `HarborRunner.remove_leftovers` looks for a trial's containers and networks under a compose project
  name without the `__env` that Harbor adds, so that part never matches. Harbor removes its own
  containers when it stops, and the image tag is removed correctly, which is why no test shows it.
  Found while writing S9; not changed here.
- The trial container keeps Docker's default capability to open raw sockets. See the threat model.
- The completion token defeats code that ends the test process early, but not
  an attacker who reads the token from the process command line. See ADR 0003.
- The worker does not re-check its lock. If Postgres restarts, the lock is lost
  silently and a second worker could start.
- The experiment detail response is not paginated.
- Every milestone is on `main`, and the repository was published on 2026-12-06. Before publication
  the history of `main` was rewritten once, so that every commit carries the owner's private GitHub
  address and his learning log, a private file, is in no commit. Commit ids quoted in notes written
  before that day no longer exist; M6 is `acdbdda`. The project's own code is under the MIT licence
  (`LICENSE`); `third_party/relai/` keeps Apache-2.0.
- A GitHub import has a 15-minute limit and no size limit, and a local import
  relies on git 2.45.1 or later for its safety (this machine has 2.50.1; the
  version is not checked).
- Another project on this machine that validated a task with the same name and
  the same content would share its controls image tag with ours.
- Two images from the hand-run controls of M0 are still on the daemon
  (`relai-controls-ledgerly--tax-rounding-half-up:5bf81754122d` and
  `:9677f5c4b493`). They are this project's; nothing has removed them.
- The gate cannot pass much on the demo benchmark: with seven development tasks, six must improve and
  none may get worse. It tests each candidate at 5% and does not correct across the candidates of a
  session. Four held-out tasks estimate almost nothing (4 of 4 is 51% to 100%). See ADR 0012.
- The cost budget stops between experiments, not within one, and a session's first experiment has no
  projection. A retried trial stops a session that has a cost budget, because only its last try's
  cost is kept. Both need work in the worker before the first paid run: a bound per trial, and a cost
  per try. Since 2026-12-06 a paid trial is never tried twice and every paid launch is checked against an
  approved amount, in any experiment (ADR 0015). A bound on a trial while it runs is still missing.
- The seal on the held-out tasks is not secrecy: the tasks are files in this repository, and an
  experiment without a bundle may run them. The database cannot know that the gate ran, and a
  statement that empties a whole table is not seen by its row triggers.
- `src/agenteval/optimization.py` is 998 lines, past the 800-line ceiling this repository keeps. Its
  read side (the views a session is shown as) is the part to move out.
- A session view computes each candidate's development and held-out results on every read. Fine for
  tens of candidates, slow for hundreds.
- The instruction file the worker writes for each try (`.data/jobs/<job>.instructions.md`) stays on
  disk, like the rest of the job's output.
- The development database holds session `m5-demo` (25 trials, from the browser check of 2026-12-05)
  and a cancelled experiment `opt.demo-loop.c0.dev` from a first try the day before.
- A bootstrap interval on fewer than 30 tasks is too narrow, and says so. Nothing repairs it.
- A request to `/compare` with one run or more than six answers 422 `invalid_request`, not the
  guard's own `too_few_runs` or `too_many_runs`, which only the command line shows.
- A run's rate counts attempts, while pass@1 and the difference weight tasks equally. They
  differ when tasks have different numbers of decided attempts, and the fronts use the first.
- A comparison is not stored. Asking for many reports and quoting one is outside any correction.
- Another project's container on this machine listens on `*:5173`. The web app still starts,
  bound to `127.0.0.1:5173`, and has to be opened under that address, not `localhost`.
- The development database now also holds experiment `m4-repeat` (66 attempts).
- The development database still holds `demo` v1, frozen before the freeze gate
  existed, with the hand-built task. `demo` v2 is the benchmark.
- The browser tests run against stand-in results. A page that only misbehaves with a real worker's
  timing is not covered by them; `make e2e` covers the worker, without a browser.
- The API has no login. No trial can reach it (tested for both kinds of agent), but any other program
  on this machine can, and a name in the audit log is whatever was typed. See ADR 0014.
- One real agent trial has run (Codex on a sign-in, 2026-12-06) and no model judge. Harbor's policy and
  the credential by name held for that one trial; an API key, Claude Code and both judge adapters' request
  layouts are unverified. Approval to spend is an environment variable with no record of who set it.
- No judge has been compared with a person or with another judge on real changes. The simulated rules
  are keyword rules and are not to be tuned. See ADR 0013.
- An unjudgeable attempt is unavailable, and the agent can cause that. The floor beside each rate shows
  what it may hide; nothing stops it.
- The first two judging requests on an empty database can both try to record a rubric: one answers 409
  and succeeds when repeated. `aes seed` records the rubrics beforehand.
- Any variable whose name reads as a credential can be named as an agent's, and a provider is a label
  nothing ties to the agent's real destination. Registering is the operator's act.
- The worker's copy of a task for a networked agent (`.data/jobs/<job>.task`) stays on disk, like the
  rest of a job's output. Repeated judging or dry-run requests add rows to append-only tables.
- A second `aes judge run` reports already scored assessments as scored again, though nothing was asked.
- The development database is at migration 0006 and holds the dry-run rows measured above. Since
  2026-12-06 it also holds the dataset `pilot-canary` v1 (one task), the agent
  `codex-signin-gpt-6.2-sol`, the experiments `pilot-stage-a-1` and `first-result`, and a consent that
  was granted and revoked. Because that agent's one trial recorded a cost, the amount check has a real
  figure to project from the next time a paid trial is started.
- `web/node_modules` holds Chromium (209 MB on disk; the download was 107 MB). It is not in git.
- Redaction does not find a secret that is encoded, split, or ordinary-looking and unknown to
  the worker; nor a lower-case `password=...`, a `--api-key value` argument, an
  `Authorization: Token ...` header or a credential name in mixed case. See ADR 0007.
- The raw trial folder under `.data/jobs/` stays unredacted on disk. It is never served, and
  nothing removes it.
- A changed or missing stored facts file makes `/attempts/{id}/checks` and the explain
  endpoints answer 409 as a whole, although the scores themselves come from the database.
- A trace page re-reads and re-parses the whole stored trajectory (at most 10 MiB).
- When collecting evidence fails as a whole, the attempt shows "not collected" and has no
  policy result at all. Each part is guarded, so this needs something like a full disk.
- The Guardian reads Python only, and module names come from paths relative to the
  repository root.
