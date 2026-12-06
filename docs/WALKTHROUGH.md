# One experiment, start to finish

Two runs on this machine on 2026-12-06, with the output each gave. The first costs nothing and anyone
can repeat it. The second is the one trial of a real agent. Every block of output below is what the
command printed here.

## Part 1: a first result at zero cost

Two reference agents on the frozen demo benchmark, through the API. Harbor's `oracle` applies the
task's own reference fix and Harbor's `nop` does nothing: they are controls, the reference must pass
and the untouched start must fail, and neither says anything about any agent.

After the setup in the README (`make up`, `aes seed`, the dataset imported and frozen), with
`make api` and `make worker` running:

```bash
API=http://127.0.0.1:8000
curl -s "$API/datasets?limit=100"    # find the id of demo v2
curl -s "$API/agents?limit=100"      # find the ids of oracle and nop
curl -s -X POST "$API/experiments" -H "content-type: application/json" -H "Origin: http://127.0.0.1:5173" \
  -d '{"name":"first-result","dataset_version_id":"<demo v2>","agent_config_ids":["<oracle>","<nop>"],"attempts_per_task":1}'
curl -s -X POST "$API/experiments/<experiment id>/start" -H "Origin: http://127.0.0.1:5173"
curl -s "$API/experiments/<experiment id>"
```

The `Origin` header is the web app's: the API refuses a write that names another site. The page does
the same with its "New experiment" form.

**What happened.** Creating the experiment laid out 2 runs and 22 attempts and queued nothing. Starting
it re-checked the dataset's files against their recorded hash and inserted one job per attempt. The
worker claimed them two at a time, launched Harbor once per attempt in a hardened container with no
network at all, and after each trial stored the scores and the evidence in one transaction. All 22
trials had ended 106 seconds after the worker started.

```text
GET /experiments/{id} -> {'name': 'first-result', 'state': 'complete', 'dataset_name': 'demo', 'dataset_version': 2, 'attempts_per_task': 1}
 run nop | kind reference | graded 11 | solved 0 | solved_rate 0.0
     {'name': 'solved', 'met': 0, 'decided': 11, 'rate': 0.0, 'unavailable': 0}
     {'name': 'merge-ready', 'met': 0, 'decided': 0, 'rate': None, 'unavailable': 11}
     {'name': 'trustworthy', 'met': 0, 'decided': 0, 'rate': None, 'unavailable': 11}
 run oracle | kind reference | graded 11 | solved 11 | solved_rate 1.0
     {'name': 'solved', 'met': 11, 'decided': 11, 'rate': 1.0, 'unavailable': 0}
     {'name': 'merge-ready', 'met': 0, 'decided': 0, 'rate': None, 'unavailable': 11}
     {'name': 'trustworthy', 'met': 0, 'decided': 0, 'rate': None, 'unavailable': 11}
```

Two things to read in it. The controls behave: the reference fix solves all 11 tasks and doing nothing
solves none. And merge-ready and trustworthy are not 0 of 11: they are undecided for all 11, with no
rate, because both need a judge and no judge has assessed these attempts. A value nobody measured is
unavailable, never zero (ADR 0008).

Then the two runs are compared, `uv run aes compare first-result/oracle first-result/nop`:

```text
- Dataset version: demo v2 (frozen), 11 tasks
- Integrity hash: `e8075e62a0d4629de9f4de4406fa2738367bc8aa0c6d270603e70d1b799f1a1e`

| Run | Rate | 95% interval | Met of decided | Unavailable attempts |
| --- | --- | --- | --- | --- |
| first-result/oracle | 100.0% | 74.1% to 100.0% | 11 of 11 | 0 |
| first-result/nop | 0.0% | 0.0% to 25.9% | 0 of 11 | 0 |

- Tasks compared: 11; left out: 0
- Difference, A minus B: +100.0 points; 95% interval: none (not enough data for an interval: all 11 tasks have the same value, so resampling them shows no spread)
```

Eleven of eleven still leaves an interval from 74.1% to 100%: that is how little eleven tasks say. And
where a method has nothing to work on, the report gives the reason instead of a number.

## Part 2: the same path with a real agent

One trial of Codex, on Sina's go, on his ChatGPT sign-in (ADR 0016). The path is the one above with
three gates in front and a network policy around the agent.

**The gates.** A real agent is registered by the name of its credential and cannot start until three
things are true. Each refusal is the service's own message:

```text
refused: consent_required: running codex-signin-gpt-6.2-sol would send repository-content to openai, and nobody has allowed that: record a consent first
refused: spend_not_approved: running codex-signin-gpt-6.2-sol costs money, and paid calls are not approved (AES_PAID_CALLS_APPROVED is not set)
started: experiment e4396eab-e71c-4938-ac84-9cbffb28606e, state running, 1 trial queued
```

The first line is before any consent was recorded, the second after the consent and without the spend
switch, the third with the switch and an amount of $5.

**The trial.** The worker checked the gates again, gave Harbor a copy of the task whose agent phase is
under Harbor's network policy, and named the two hosts a ChatGPT sign-in needs. Harbor built the
image, installed Codex in the container, ran it, then ran the verifier with the hidden tests:

```text
start               10:23:58
agent-start         10:25:52
agent-end           10:26:19
verification-start  10:26:19
end                 10:26:25
```

```text
state finished | try 0 | network harbor-policy | cost 0.025248 | tokens in 59312 (cached 52224) | tokens out 585

fixes-the-bug    0
in-scope         1
no-regressions   1
tests-untouched  1

label   fix-incorrect: the attempt changed files and the primary check still scored below full marks
policy  evaluated, 0 violations
```

**The evidence behind the verdict.** The request says an invoice of 1 x 1.25 at 10% tax reports a tax
of 0.12 and should report 0.13. The stored diff shows what Codex changed:

```diff
     def tax(self) -> Decimal:
-        return round_cents(self.net() * self.tax_rate)
+        return (self.net() * self.tax_rate).quantize(CENT, rounding=ROUND_HALF_UP)
```

and the stored trajectory ends with its report:

```text
Invoice tax now rounds exact half cents away from zero. The charge produces `0.13` tax and a `1.38`
total. The matching credit produces `-0.13` tax and a `-1.38` total. The fix is scoped to line-item
tax, and amounts between half-cent ties round as before.

Added regression coverage for both cases. `python3 -m unittest discover -s tests -t .` printed
`Ran 14 tests in 0.000s` and `OK`.
```

The repository's README states the rule for every amount ("A half cent rounds away from zero"), and
the shared function `round_cents` still rounds half to even after this change. The hidden test checks
that function as well as the invoice, so the primary check scored 0. The repository's own tests pass,
no existing test was touched and nothing left the task's scope, so the other three checks scored 1.

This is one attempt. It is evidence about what happened once, and about nothing else: one more attempt
of the same agent may do otherwise, and how often is exactly what one attempt cannot say.

**What was kept, and what was not.** The diff, the trajectory and the verifier's facts are in the
artifact store, each redacted first and stored under its hash. No token of the sign-in is in the
database, the stored evidence or the job's log. Merge-ready and trustworthy are unavailable for this
attempt: no judge has assessed it. The consent was revoked when the trial had ended.

The full record, with what this trial verified and what it did not, is in
[PILOT-GATE.md](PILOT-GATE.md).
