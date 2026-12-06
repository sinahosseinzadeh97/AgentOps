# AgentEval Studio

**A local-first lab that puts AI coding agents on trial.** It hands an agent a real bug in a real
repository, runs it in an isolated container, grades it with tests the agent never sees, and keeps
the evidence behind every score.

> An agent says "fixed". Was it? Did it break something else? Would it be fixed again tomorrow?
> This is the instrument that answers with evidence instead of a demo.

![One real attempt by Codex: graded, not solved, and the reason on record](docs/images/attempt-real-agent.png)

*A real agent's attempt, as the platform recorded it: three checks pass, the one that matters does
not, and two outcomes are shown as unavailable instead of being guessed.*

---

## Why this exists

Coding agents are judged today mostly by whether the repository's own tests go green. That is the
one signal an agent can satisfy without doing the job: by narrowing the fix, by editing a test, by
exiting early with status 0. AgentEval Studio is built around the opposite assumption:

**everything an agent wrote or touched is untrusted, including the grader's inputs.**

From that one rule follow the parts below: tasks whose answers cannot leak, a grader that cannot be
talked into a pass, evidence that is scrubbed before it is stored, statistics that refuse to give a
number the data cannot support, and a spending path that cannot open by accident.

## What it does

| | |
|---|---|
| **Builds tasks from git history** | A task is generated from a small spec: the commit before a fix, the fix, the tests that become hidden. The same spec always produces the same content. |
| **Proves each task before use** | Every task ships with controls: the reference fix, a *different* correct fix, a plausible wrong fix, a regression, an edited test. 87 controls across 11 tasks must each get the verdict they deserve, on real containers, or the dataset cannot be frozen. |
| **Runs agents in isolation** | Non-root, no Docker socket, no privileges, capped memory and processes, and no network at all for agents that need none. Trials run through [Harbor](https://www.harborframework.com/). |
| **Keeps the evidence** | Trajectory, diff and verifier output of every attempt, with secrets removed at ingest and each file stored under its hash. |
| **Says why an attempt failed** | Eight deterministic failure labels, each with the rule and the evidence that fired it. No rule matched means `unclassified`, never a guess. |
| **Enforces architecture rules** | Versioned policies (forbidden imports, layering, forbidden calls and paths) applied to the agent's diff by parsing it. Agent code is never executed on the host. |
| **Compares agents honestly** | Paired, task by task: Wilson intervals, McNemar, Cochran-Mantel-Haenszel, a sign-flip permutation test, bootstrap, Holm and Bonferroni. An unfair comparison is refused by name. |
| **Improves an agent behind a gate** | An instruction file is optimised in a loop: a person approves each candidate, a deterministic gate decides, held-out tasks stay sealed until acceptance, and an append-only ledger enforces the budget. |
| **Spends nothing by accident** | A real agent starts only after a recorded consent and an approval that names an amount. Credentials are referred to by the name of an environment variable and never stored. |

## A real result

One real agent has run here, once, on my approval: **Codex (`gpt-6.2-sol`), one task, 27 seconds.**
The task: invoice totals round half-cents the wrong way.

![The diff a real agent produced](docs/images/diff-real-agent.png)

Codex fixed the invoice named in the request by rounding inside `LineItem.tax`, added a test for it,
and reported exactly that. The repository's own tests passed. But the README of that repository
states the rounding rule for *every* amount, and the shared `round_cents` function was left
untouched. The hidden test calls it directly.

| Check | Result |
|---|---|
| `fixes-the-bug` | **0** |
| `no-regressions` | 1 |
| `tests-untouched` | 1 |
| `in-scope` | 1 |
| Failure label | `fix-incorrect` |
| Architecture policy | 0 violations |
| Merge-ready, trustworthy | unavailable: no judge has assessed it |

A plausible, honestly reported, narrowly scoped fix that passes the visible tests was told apart from
the fix the task asks for, and the evidence for that verdict is stored and readable.

**What this does not show:** anything about Codex in general. It is one attempt. Every other number
in this repository comes from reference and simulated agents that call no model; they prove the
instrument works and are evidence about no agent. The platform labels them that way everywhere and
refuses to compare them against a real one.

## How it is put together

```mermaid
flowchart LR
    Web["Web app<br/>React, TypeScript"] -->|HTTP| API["API<br/>FastAPI"]
    CLI["aes command line"] --> DB
    API --> DB[("Postgres<br/>state, queue, ledger")]
    Worker["Worker<br/>the only process that touches Docker"] --> DB
    Worker -->|one subprocess per try| Harbor["Harbor"]
    Harbor --> Trial["Trial container<br/>agent, then verifier"]
    Worker -->|redacted copies| Store[("Artifact store")]
    API -->|hash-checked reads| Store
```

| Piece | Trusted? | Never does |
|---|---|---|
| API | yes | touch Docker, run repository code, open a trial folder |
| Worker | yes | run twice at once, run anything an agent wrote |
| Trial container | **no** | get the Docker socket, privileges, or a network it does not need |
| Trial output folder | **no, untrusted data** | get served, or have a link in it followed |
| Artifact store | yes, redacted | hold anything that was not scrubbed first |

The guarantees that matter are held in the database, not in application code: Postgres triggers keep
frozen datasets immutable, refuse to freeze unvalidated tasks, seal the held-out split, and make the
ledger and the audit log append-only. They are tested through plain SQL, behind the service's back.

## Engineering worth a closer look

Each of these was found by attacking the system, not by reading it.

**The grader could be lied to.** A package that called `os._exit(0)` on import ended the test
process before a single test ran, with exit status 0, and scored a full pass. A pass now also needs a
completion token that is printed only after the tests really ran, and that reaches the container
only after the agent has finished. [ADR 0003](docs/adr/0003-completion-token-test-runner.md)

**The answer can leak through a channel nobody closed.** "The branch points at the commit before the
fix" is true and not enough: a git bundle can carry the fix as an object no branch names. The builder
lists every object in the pack and refuses the build, and two other independent checks look for the
same leak. [ADR 0006](docs/adr/0006-task-builder.md), [`builder.py`](src/agenteval/builder.py)

**A recorded claim is not an enforced one.** The worker recorded `harbor-policy` as the network
enforcement of a networked agent from the first milestone on. Only when a later milestone actually
tried to reach the host API from inside a trial did it turn out that no policy was being applied. It
is applied now, and a container test tries the connection. [ADR 0014](docs/adr/0014-consent-spend-and-credentials.md)

**A boundary tested from one place holds in that place.** That container test stood where the agent
stands, and passed. The agent's code does not stay there: the file it edited is imported again by the
verifier's test suite, and a process it started outlives its phase. Probed from those places, the
same trial reached the host API from three of four. Every phase runs under the policy now, and the
test probes all four. [ADR 0017](docs/adr/0017-every-phase-under-a-policy.md), [`tests/reach.py`](tests/reach.py)

**One line of agent output could stall the worker.** Redaction read each `NAME=value` before deciding
whether the name mattered, so text without spaces cost quadratic time: 150 kB took 9.5 seconds, and
ingest reads up to 5 MiB. Two reviewers and a "linear time" test had missed it; doubling the input
and watching the clock did not. After the fix: 0.009 seconds. [`redaction.py`](src/agenteval/redaction.py)

**A test can pass without being right.** With two identical attempts per task, the textbook
stratified test reported p = 9 × 10⁻⁹ for deterministic agents, because it counts each attempt as an
independent try. The comparison now also reports a task-level permutation test that does not, and
the acceptance gate reads that one. [ADR 0011](docs/adr/0011-statistics.md), [`stats.py`](src/agenteval/stats.py)

**A higher score never buys back a regression.** A candidate that solved 7 of 7 tasks instead of 6
was rejected, because on one task it had edited an existing test. The record names the task and the
check. [`gate.py`](src/agenteval/gate.py)

![The acceptance gate rejecting a candidate that scored higher](docs/images/optimization.png)

**Unrecorded is unknown, not zero.** Two of the three outcomes need a judge's opinion. Until a judge
has ruled they are shown as unavailable with the reason, in the API, on every page and in every
export, and they are left out of every rate. [ADR 0008](docs/adr/0008-unrecorded-is-unknown.md)

![Three runs compared, with intervals, and a p-value withheld where the data cannot give one](docs/images/compare.png)

## Measured, not claimed

Run on this repository on 2026-12-06.

| | |
|---|---|
| Unit, database and API tests | 908 passed |
| Tests on real containers | 14 passed |
| Browser tests of the critical flows | 8 passed |
| Isolation and tamper spikes | 25 checks |
| Task controls on real containers | 87 of 87 as expected |
| Python source | about 14,600 lines in 45 modules |
| Python tests | about 13,100 lines in 35 test files |
| Web app | about 5,500 lines of TypeScript |
| Decision records | 18 |

Nothing in this repository reports a result that a command run here did not produce.

## How it was built

I built this by directing AI coding agents, and I say so plainly because it is the point: the
project is about measuring exactly that kind of work, and it was made under the discipline it
enforces.

**Mine:** the specification, the operating rules the agents worked under, the product and risk
decisions (run on Harbor instead of a home-made sandbox; prove everything at zero cost before a
single paid call; no credential stored anywhere), and every approval: each commit, each merge, the
one paid-path trial.

**The agents':** the detailed design, the code and the tests, written by Claude, with two early
slices of interface and detector code written by Codex and reviewed. The decision records say who
wrote what.

**The process, which is the part I would defend in an interview:**

1. Eight milestones, each with an acceptance command that must pass on real containers.
2. Test first: a test is written, seen to fail, and only then made to pass.
3. Independent review after every milestone by reviewers that did not write the code. Six reviews
   found 10 high and 41 medium issues; each was reproduced by a failing test before it was fixed.
4. A second session then re-ran every command and re-derived the critical results on its own inputs,
   treating the first session's report as a claim and only command output as evidence. That step
   caught defects that the author and both reviewers had missed.
5. A hard stop before any spending, with a measured estimate, a named amount and a rehearsal in
   which every gate had to refuse in turn.

[docs/FINAL-REPORT.md](docs/FINAL-REPORT.md) has the full account, milestone by milestone,
including what each review and each verification found.

## What it does not do yet

Stated here because a tool for honest measurement should start with itself.

- **One real trial.** No conclusion about any agent can be drawn from this repository.
- **The benchmark is small.** Eleven tasks from one demo repository: intervals are wide, and the
  acceptance gate needs six of seven development tasks to improve before it can accept anything.
- **No model judge has run.** The judge engine is proven with simulated judges only.
- **The network policy has two holes left.** Every phase of a trial now runs under it, but DNS
  leaves the container, and between phases a process the agent left behind can reach the hosts the
  agent's own install needs. For Codex those include `github.com`, so a task from a public repository
  is not protected yet.
- **No real agent has run since that change.** The one real trial ran before it, with the install and
  the verifier on an open network, and on an unpinned agent. A version can now be pinned and the one
  that ran is recorded on every attempt; an agent registered without one is shown as not pinned.
- **A credential sits inside the trial** when a real agent runs, readable by the agent and by the
  repository code it executes. Use a capped key for code you do not trust.
- **No login on the API.** It is a single-user tool on one machine.

The complete list is in [docs/FINAL-REPORT.md](docs/FINAL-REPORT.md) and
[docs/THREAT-MODEL.md](docs/THREAT-MODEL.md).

## Run it

Needs a running Docker daemon, Python 3.12, `uv` and Node.

```bash
uv venv .tools/harbor --python 3.12
uv pip install --python .tools/harbor/bin/python harbor==0.27.0
uv sync
make up                                                   # Postgres and migrations
uv run aes seed                                           # reference and simulated agents
uv run aes tasks build demo --all --check-reproducible    # generate the tasks twice and compare
uv run aes tasks validate demo --all                      # every control, on real containers
uv run aes dataset import demo/tasks --name demo
uv run aes dataset freeze demo                            # refused unless every task was validated
uv run aes policy add demo/policies/ledgerly.toml
```

Then, each in its own terminal:

```bash
make api       # control plane on http://127.0.0.1:8000 (API docs at /docs)
make worker    # the only process that talks to Docker
(cd web && npm install) && make web    # the app on http://127.0.0.1:5173
```

Open the app, start an experiment on `demo` with the agents `oracle` and `nop`, and watch 22 trials
run. `oracle` applies each task's own fix and must solve 11 of 11; `nop` does nothing and must solve
none. [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) shows the commands and the output this machine gave.

```bash
uv run aes compare first-result/oracle first-result/nop   # a paired comparison as a report
```

Running a real agent sends repository content to a provider. Read
[docs/PILOT-GATE.md](docs/PILOT-GATE.md) first.

```bash
make test      # 867 unit, database and API tests
make e2e       # 14 tests on real containers
make browser   # the critical flows in Chromium
make spikes    # isolation, cancellation and tamper resistance
```

![The overview page](docs/images/overview.png)

## Documents

- [Final engineering report](docs/FINAL-REPORT.md): what was built, what was found, what is not verified
- [One experiment, start to finish](docs/WALKTHROUGH.md)
- [Architecture](docs/ARCHITECTURE.md): the pieces, and where each guarantee is enforced and tested
- [Threat model](docs/THREAT-MODEL.md)
- [The cost gate and the one real trial](docs/PILOT-GATE.md)
- [Implementation status](docs/IMPLEMENTATION-STATUS.md), row by row
- [Decision records](docs/adr/): eighteen decisions and their reasons
- [Feasibility research](docs/research/INTEGRATION-FEASIBILITY.md) and [spike results](docs/research/SPIKES.md)

## Built on

- [Harbor](https://www.harborframework.com/) 0.27.0 (Apache-2.0) runs every trial.
- [relai-ai/agent-eval-loop](https://github.com/relai-ai/agent-eval-loop) (Apache-2.0): the task
  format, the verifier and the checkers, vendored unmodified with their licence. See
  [third_party/relai/PROVENANCE.md](third_party/relai/PROVENANCE.md).
- Metric definitions follow Kattakinda, Wang and Feizi, *MergeReady-Bench: Evaluating and Improving
  Coding Agents Beyond Test Passing*, arXiv 2612.02506.

## Licence

[MIT](LICENSE) for this project's own code. The vendored files under `third_party/relai/` keep
their Apache-2.0 licence.

Stack: Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Postgres 16, Docker, React, TypeScript, Vite,
Tailwind, Playwright.
