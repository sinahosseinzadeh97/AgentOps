# ADR 0012: A candidate replaces the champion only through a deterministic gate, and the held-out split is sealed

Date: 2026-12-04. Status: accepted.

## Context

M4 can say whether two runs differ. M5 uses that to change an agent: propose a new instruction
file, run it, keep it if it is better. Three things go wrong in such a loop if nothing stops them.
A candidate that solves more tasks and edits an existing test on the way looks like progress. A
loop that tries many candidates on the same tasks will find one that fits those tasks. And a loop
around a paid agent spends money until somebody notices.

The only agent this machine may run for free is simulated, so the loop is built and proven on an
agent whose behaviour its instruction file decides. Nothing it scores is evidence about a real
agent.

## Decision

**The loop**

1. **A session belongs to one agent and one frozen dataset version, and its limits never change.**
   The baseline instruction bundle is candidate 0 and the first champion. Raising a budget in the
   middle would make it no budget, so the database refuses any change to a session but its champion.
2. **A candidate is a file a person supplies**, through the API or the command line. A
   model-backed proposer is a registered interface (`optimization.CandidateProposer`), marked
   unverified and not available: it has never run here, and using it is a paid call.
3. **A person approves a candidate before any trial is spent on it.** The database holds this too:
   a candidate cannot have an experiment without an approver.
4. **A candidate moves along one state machine**: proposed → approved → evaluating → accepted,
   rejected or inconclusive; accepted → rolled back. Each move is a compare-and-set update
   (`states.py`), and a trigger refuses any other move, a deletion, and a change to a recorded
   decision. The verdict a decision records must agree with the state. One candidate is evaluated
   at a time: while one awaits the gate, no other candidate's trials are queued.

**The gate** (`gate.py`, a pure function of recorded results)

5. **Two criteria, both on the development tasks.** First, no critical check regressed on any task.
   Critical are a task's code checks other than its primary one (`no-regressions`,
   `tests-untouched`, `in-scope`): a check regresses when its mean score over the attempts falls.
   The Guardian counts as one: a violation the champion's attempts on that task do not show is new.
   A violation is its rule, path and detail, without the line, so moved code is not new. Second,
   the solved rate is higher and the task-level test of ADR 0011 (`stats.sign_flip` on the per-task
   differences, two-sided, alpha 0.05) supports it.
6. **A higher aggregate never buys back a regression.** The primary check is not critical: losing
   it on one task lowers the solved rate, which is what the test weighs.
7. **Three verdicts.** A criterion that fails on recorded evidence rejects. Complete results that
   cannot support the claim (one task, or no task that differs) are "not supported", which is a
   rejection with that reason. A criterion that cannot be evaluated, because a score, an outcome
   or a policy result was not recorded, is unavailable, which is never a pass and never a failure
   (ADR 0008). With nothing failed and something unavailable the verdict is inconclusive and the
   champion stays. The same file can be put forward again as a new candidate, at the cost of an
   iteration. A policy result that skipped a changed file counts as unavailable: it cannot say the
   file is clean. So does a policy that is recorded for the task's repository and has no result
   for an attempt: no result is not an empty result.
8. **The gate decides once, on trials that have ended, against the champion of that moment.** The
   decision is stored with what it rests on: both candidates' ids, bundle hashes and experiments,
   the per-task rates, every regression and every missing value, the test with its seed. It never
   changes afterwards. The seed is fixed and the gate takes no parameter: a seed the caller could
   choose could be chosen until a borderline candidate passes.

**The held-out split**

9. **Everything above reads development tasks only.** Held-out tasks run once, for a candidate the
   gate accepted, and for nobody else: not for the baseline, not for a rejected candidate.
10. **The seal is in the database as well as in the service** (migration 0004). A run that carries
    an instruction bundle leaves the development split only together with the record of a held-out
    evaluation of an accepted candidate with that bundle, checked when the transaction commits. An
    experiment's split, its dataset version and a run's bundle never change, and an experiment on
    one split cannot hold an attempt on a task of another. A run with a bundle is also refused on
    a development task that another frozen dataset version holds out: the split is a label on a
    dataset version, and relabelling the same tasks in a new one would open them to every candidate.
11. **Every look is numbered, by the database.** The record is append-only and holds one row per
    candidate. A result carries its number within the session and its number among all sessions on
    that dataset version, and it is the second that decides its worth: a new session is not a fresh
    start. A result after the first carries a note: what was tried after an earlier look was chosen
    knowing its result.
12. **A held-out result is a report, not a second gate.** The session shows no held-out number
    until every held-out trial has ended. A person reads it and may roll back. Had the loop
    rejected on it by itself, the held-out tasks would select candidates on every iteration and
    estimate nothing.

**Rollback**

13. **An earlier champion can be restored, with a reason.** Every champion crowned after it becomes
    rolled back, in the order of the crownings, not of the candidates' numbers. Nothing is erased:
    the champion history is append-only, and a rolled-back candidate keeps its decision and its
    held-out result.

**Limits and the ledger**

14. **Three limits, checked in this order before any trial is queued**: iterations (candidates
    whose development trials were queued), the attempt budget (trials queued in all, the baseline's
    and the held-out ones included), the cost budget. A session queues one experiment at a time.
    A refusal carries the limit's code. Acceptance does not depend on what is left: a candidate the
    gate accepts stays accepted when its held-out trials do not fit, and its decision says why they
    were not queued.
15. **The ledger is append-only and budgets are read from it.** `reserved` is trials queued.
    `settled` is entered once every trial of an experiment has ended: the trials that ran, the cost
    they recorded, and how many recorded none. Reading a session enters what has ended, once.
16. **A cost that was not recorded is unavailable, never zero.** Under a cost budget, one ended
    trial without a recorded cost means nobody can show the budget holds, so nothing more is queued
    (`cost_unverifiable`). A trial that was tried more than once counts as such a trial: only its
    last try's cost is kept, so what the earlier tries spent is unknown. A session for an agent
    that can reach a model (it is of kind `real`, or names a model, or needs a network, whatever it
    is labelled) must have a cost budget, in the service and in the database, and an agent
    configuration never changes once recorded. A session for an agent that calls no model may have
    none, and then nothing needs verifying. A reported cost that is negative, or too large for its
    column, is not recorded as a cost.
17. **The cost budget is a stop between experiments.** It is checked against the recorded spend
    and a projection (the mean recorded cost per trial times the trials about to be queued). It
    cannot stop an experiment midway, and a session's first experiment has no projection.

**Instruction bundles**

18. **A bundle is immutable data**: at most 64 KiB of UTF-8, stored byte for byte under the SHA-256
    of its content, which the database recomputes. A change is a new version. A run names the
    bundle it was given.
19. **The text is untrusted and the host never interprets it.** The worker writes it to a file in
    the jobs folder; an agent that takes instructions gets the path in the kwarg whose value is
    `bundle:`, and copies the file into its trial. The simulated agent's directives are read by a
    program that runs inside the container (`harbor_ext/instructed_decide.py`), in one pass.

## How it was checked

`tests/test_gate.py` pins the rule on hand-written outcomes: acceptance, rejection for each
critical check and for a new Guardian violation, an improvement the test does not support, and
every way a value can be missing. `tests/test_optimization.py` runs the loop without a container
and writes to the database behind the service's back: each trigger above is exercised through plain
SQL. `tests/test_bundles.py` times the two things that read an instruction file on inputs twice as
large. `tests/test_e2e_optimization.py` runs one loop on real containers through the API: a first
candidate accepted (0 of 7 to 6 of 7, exact p = 0.03125), a second rejected although it solved 7
of 7, because `tests-untouched` fell from 1 to 0 on one task, held-out attempts counted as zero
until acceptance and four after it, a rollback, and each limit refusing.

Two independent read-only reviews followed, one for correctness and one for security. No critical
finding. Of eight medium findings, seven were reproduced and fixed, each with a test that failed
first, and one is stated as a limit below. Decisions 4, 7, 8, 10, 11, 13 and 16 carry what they
changed.

The sign-flip test's level was measured on the synthetic samples of ADR 0011: p < 0.05 in 3.7% of
300 when the agents have the same chance on every task and in 3.0% when they differ task by task
without differing on average, where CMH gives 3.3% and 25%. It found a real difference (0.7
against 0.4, 20 tasks, 3 attempts) in 94 of 100 samples.

## What this does not show

- **Nothing about a real agent.** Every loop so far ran a simulated agent. Its decisions say so.
- **The demo benchmark can barely pass the gate.** With m tasks that differ, the smallest possible
  p-value is 2 × 0.5^m, so six of the seven development tasks must improve and none may get worse.
  A real improvement on three tasks is rejected as unsupported, and the decision says that no
  outcome could have been enough.
- **No correction across the candidates of a session.** Each candidate is one test at 5%. A session
  that tries twenty candidates that change nothing will, more often than not, accept one. The
  iteration limit bounds this, and the held-out evaluation is there to catch it.
- **Four held-out tasks estimate almost nothing.** Four of four has a 95% interval from 51% to
  100%. The mechanism is proven; the number is not worth reading.
- **The seal is not secrecy.** It covers the loop's own records. The held-out tasks are files in
  this repository, an ordinary experiment without a bundle may run them, and a person can read
  both. The page of the held-out experiment itself shows each attempt as it ends, like any
  experiment. On a single-user machine the seal makes peeking visible and deliberate, not
  impossible.
- **The database cannot know that the gate ran.** It holds that a candidate marked accepted
  carries a decision that says accept, and that a held-out evaluation is recorded only for such a
  candidate. Somebody who writes all of those rows by hand, in order, gets through, and emptying a
  table with one statement is not seen by a row trigger. That is the local user with database
  access, whom the threat model leaves out. The triggers are there to catch a mistake in the
  service.
- **A retried trial stops a session that has a cost budget.** Its earlier tries' cost is unknown,
  the ledger is append-only, and so that session cannot continue. Before a paid run, the worker
  should keep a cost per try.
- **A strict regression rule rejects noise.** With repeated attempts of an agent that varies, one
  failed check in three attempts against three of three is a regression here. That is the side to
  err on, and it will cost real candidates.
- **A new violation is told from an old one by its text.** A rule whose message changes with
  unrelated code would make an old violation look new.
- **The cost budget does not bound one experiment**, as decision 17 states. Before the first paid
  run this needs a per-trial bound the agent itself enforces.

## Alternatives

- **Let the gate read CMH, or two rates.** Rejected in ADR 0011: CMH takes the tasks as given and
  counts copies of a deterministic attempt as evidence.
- **A one-sided test.** It would let five improved tasks pass. Rejected for now: one alpha, read
  one way, everywhere in the platform. Worth revisiting with a larger benchmark, not to make seven
  tasks pass.
- **Read a missing value as a failure.** It turns an infrastructure failure into a verdict about
  the candidate. Read it as a pass: never.
- **Reject automatically when the held-out result is worse.** Rejected, decision 12.
- **Run the baseline on the held-out tasks, for reference.** Not built: it is one more look before
  any candidate exists, and a candidate's own development rate is the reference (far above its
  held-out rate means it fits the development tasks). It could be added as a counted look.
- **Let the simulated agent report a made-up cost, to show the numeric cap on containers.**
  Rejected: an invented number in the cost column. The cap is tested with recorded costs written
  by a test, and on containers the session with a cost budget stops as unverifiable.
- **Exempt agents that call no model from `cost_unverifiable`.** Rejected in favour of one rule:
  such a session simply has no cost budget.
- **Record refusals in the ledger.** Not built: a refused request rolls back. The session shows
  which limit refuses now.
- **Let the caller choose the test's seed, as the compare report does.** Removed after the security
  review: a report is read, a gate decides, and a decision must not have a knob.
- **Refuse emptying an append-only table with a statement trigger.** Not built: every test clears
  its tables that way, and the earlier append-only tables have the same gap.
- **Have the worker settle the ledger when an experiment ends.** Rejected: it couples the worker to
  the loop, and a cancelled experiment ends later than its cancellation. An idempotent entry on
  the next read is simpler.
