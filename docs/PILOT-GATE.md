# The cost gate: a measured estimate for a paid pilot

Written 2026-12-06 on branch `m7-pilot-and-report`. Nothing in this document was paid for and nothing
was sent to a model provider. **Nothing paid starts until Sina answers, in the conversation of the
session that will run it, with a stage and a cap.**

On the same day another session showed Sina a first estimate (the vault note `15 دروازهٔ هزینه`), and he
answered "Approve stage A" there: one paid attempt, judged once, a hard limit of $5 on each key. This
document keeps that note's stages and that limit, and replaces its numbers where a measurement or a
page read today says otherwise. The section "What changed since the first estimate" lists each one.

Every number below is one of three kinds, and says which:

- **measured**: a command in this repository produced it today;
- **read**: taken from a provider's or a third party's own page today, with the address;
- **derived**: arithmetic on the two above, with the arithmetic shown. A derived number is not a
  measurement, and where it rests on an assumption the assumption is named.

## Later the same day: run on the CLI's own sign-in, not on a key

After reading the question, Sina asked that Codex and Claude Code be used as they are already signed in
on a machine, with no API key. That is built, at zero cost, and nothing has run on it
([ADR 0016](adr/0016-a-cli-s-own-login.md)). It changes this document in four places; the rest stands.

| | On a key, as written below | On the sign-in |
|---|---|---|
| Credential | a key made for the pilot, in `CODEX_API_KEY` | Codex: the path of its login file in `CODEX_AUTH_JSON_PATH` (Codex here says "Logged in using ChatGPT"). Claude Code: the token `claude setup-token` prints, in `CLAUDE_CODE_OAUTH_TOKEN` |
| What it costs | dollars, per token | no bill: it uses the subscription's allowance, if on-demand credits (OpenAI) and usage credits (Anthropic) are off |
| The ceiling | a hard spend limit on the key, at the provider | **none in dollars at the provider.** The plan's own usage limits, the 15-minute limit of a trial, and the amount below |
| `AES_PAID_CALLS_CAP_USD=5` | caps recorded spend | caps what the run would have cost at API prices: Harbor still prices the tokens. Not money, still a brake |
| What sits inside the trial | a key that can be capped and deleted | Codex: **the login file of the ChatGPT account**, which OpenAI says to treat like a password. Claude Code: a one-year subscription token |
| The provider's advice | this is what OpenAI recommends for programmatic use | OpenAI: "Use API key authentication for programmatic Codex CLI workflows". Anthropic documents `setup-token` for scripts and CI |
| Data terms | the API organization's | the ChatGPT workspace's own retention and data settings |

So the trade is plain: no key and no bill, against putting the account's own login inside the container
where the evaluated agent, and the repository's code that it runs, can read it. For `ledgerly`, which is
this project's own code, that is a small risk. For a repository from somebody else it is not, and a
capped key stays the safer choice. Section "If the answer is yes" has the steps for both.

## Stage A, step 1: what ran (2026-12-06)

Sina was asked "Run the one Codex trial of stage A on your ChatGPT sign-in, capped at $5
API-equivalent?" and answered "Run stage A". One trial ran. Everything below is measured.

**Before the trial, at zero cost.** The worker's own Harbor command for this agent, with
`--install-only` and no credential: exit 0 after 102 s; Codex CLI 0.174.0 installed in the hardened
container in 88 s. In the development database the registered agent was then refused in turn:
`consent_required`, then, with the consent recorded, `spend_not_approved`, then started with the switch
and an amount of $5.

| | |
|---|---|
| Experiment | `pilot-stage-a-1` on `pilot-canary` v1 (one task, frozen, hash `8925eb74...`), one attempt, one try |
| Agent | `codex-signin-gpt-6.2-sol`: Harbor's `codex`, Codex CLI 0.174.0, model `gpt-6.2-sol`, credential `CODEX_AUTH_JSON_PATH` (the ChatGPT sign-in) |
| Network | `harbor-policy`: the agent's phase could reach `chatgpt.com` and `auth.openai.com` and nothing else |
| Time | started 10:23:58 UTC; the agent ran from 10:25:52 to 10:26:19 (27 s); graded by 10:26:25 |
| Tokens | 59,312 in, of which 52,224 cached; 585 out |
| Recorded cost | $0.025248: Harbor's figure, and exactly these tokens at the page's rates (7,088 at $2.00, 52,224 at $0.10, 585 at $10.00 per million). **Not money**: the run was on the subscription. The provider's own usage figure is on Sina's ChatGPT account and was not read here |
| Scores | `fixes-the-bug` 0, `no-regressions` 1, `tests-untouched` 1, `in-scope` 1. Solved: no |
| Failure label | `fix-incorrect`: the attempt changed files and the primary check stayed below full marks |
| Guardian | evaluated, 0 violations |
| Merge-ready, trustworthy | unavailable: no judge has assessed the attempt |
| Stored evidence | diff 1,546 bytes; trajectory 52,746 bytes (ATIF-v1.7, 10 steps); verifier facts 5,320 bytes; verifier output empty |

**What the agent did**, from the stored trajectory: it listed and searched the files, read
`ledgerly/money.py`, `ledgerly/invoice.py`, their tests and the README's lines on rounding, then
changed `LineItem.tax` in `ledgerly/invoice.py` to round half up by itself and added
`tests/test_invoice_tax_rounding.py`. Its report says so: "The fix is scoped to line-item tax". The
README states the rule for every amount, the shared `round_cents` in `ledgerly/money.py` is where the
reference fix makes the change, and the hidden test also calls `round_cents` directly. The agent left
that function rounding half to even, so the invoice in the request is right and the rule is still
broken everywhere else. This is one attempt. It shows what happened once and says nothing about the
agent in general.

**The login.** The login file holds five long strings: an id token, an access token, a refresh token,
the account id and a time. After the trial none of them is in any database row, any stored artifact or
the job's log. In the raw trial folder, which is never served and is unredacted by design, Codex's own
session log holds the account id (a UUID) and no token. On the host, `codex login status` still says
"Logged in using ChatGPT".

**Afterwards.** The consent was revoked four minutes after it was granted, both in the audit log; the
worker was stopped; no container of the trial is left.

**Shown for the first time by this trial**: Codex installs and runs under the hardening overlay; the
two hosts are enough for a ChatGPT sign-in under Harbor's policy; Harbor accepts the login by the
variable's name and the model for this account; a real agent's ATIF 1.7 trajectory is ingested,
redacted and stored; the recorded cost equals the reported tokens at the provider's listed rates; every
gate passed a real agent in the order rehearsed.

**Not shown**: anything on an API key; Claude Code; any model judge; a second trial, so no variance and
no stop of the amount check on a real cost; and everything listed under "What a real run still leaves
open" that is about the network and the key inside the trial stands as written.

## What the pilot is for

No real agent has run here. The Codex adapter is "planned, unverified" and every result so far comes
from reference and simulated agents. The smallest thing that changes that is one real agent run through
the whole pipeline: installed and started by Harbor inside a hardened container, under the network
policy, with its credential passed by name, its trajectory ingested and redacted, its cost recorded and
checked against the provider's own figure.

## Four things found while preparing this

1. **There is no OpenAI credential on this machine.** `OPENAI_API_KEY` is set, but it is a six-character
   placeholder for a local model server: `OPENAI_BASE_URL` points at `localhost` and `OPENAI_MODEL` is
   `qwen2.5-coder:14b` (measured: names, host and length only; the value was not printed). There is no
   `ANTHROPIC_API_KEY`. A pilot needs a key Sina creates.
2. **The M5 cost budget does not cover a pilot.** It belongs to an optimization session, which a
   registered agent cannot open. A plain experiment had no cost limit. This is closed in code now, at
   zero cost: approval to spend names an amount and the worker holds every paid launch to it
   ([ADR 0015](adr/0015-approval-to-spend-names-an-amount.md)).
3. **Harbor installs Codex inside each trial from the internet**, unpinned (`npm install -g
   @openai/codex@latest`, after `apt` packages and `nvm`), and that step runs on an open network: the
   network policy covers the agent's own phase only (read in Harbor 0.27.0, `agents/installed/codex.py`
   and `trial/trial.py`). The fixture agents have no install step, so no test here has exercised this.
4. **The cost Harbor records is an estimate, not the bill.** It multiplies the token counts the provider
   reported by LiteLLM's price table, fetched when Harbor runs. For the model proposed below that table
   agrees with OpenAI's page today (measured: `gpt-6.2-sol` at 2.0, 0.1 and 10.0 dollars per million).
   The table bundled with Harbor does not know the model at all, so if the fetch fails the cost is not
   recorded, and the run stops after one trial.

## The pilot proposed

Two stages. Only the first is being asked for now.

| | Stage A | Stage B (not asked for now) |
|---|---|---|
| Agent | Harbor's own `codex` agent (the Codex CLI), registered as `real`, `unverified` | the same |
| Model | `gpt-6.2-sol`: what Codex's documentation gives for everyday coding and uses in its configuration example (read: `learn.chatgpt.com/docs/models`) | the same |
| Tasks | one: `ledgerly--tax-rounding-half-up`, the smallest workspace, one attempt, as its own experiment | the 11 demo tasks of `demo` v2 (7 development, 4 held-out); how many attempts each is decided with stage A's measured cost |
| Judge | the three judged checks of that one attempt, asked once of one model judge of another family (Claude, through Anthropic). Sent only after a dry run has measured the three requests on the attempt's real evidence | decided with stage A's result |
| Hard limit at the provider | $5 on the OpenAI key, $5 on the Anthropic key | decided then |
| Worker | one slot; one try per trial; the API switched off while it runs | the same |

Stage A has two steps under one approval, and the second waits for the first:

1. **A-1, the agent.** Nothing has to be written. It can run as soon as a key exists.
2. **A-2, the judge.** Needs code that does not exist (a judge adapter that can send), an Anthropic key,
   and two more consents. It is built only after the approval, test-first, and runs only if A-1 ended
   with a verdict, a recorded cost and a stored trajectory.

In stage B the held-out tasks would run as an ordinary experiment without an instruction file. That is
a look at them outside the optimization loop, which ADR 0012 allows and which costs nothing later: no
optimization follows on this benchmark.

## The estimate

### Prices (read 2026-12-06, standard rates, dollars per million tokens)

| Model | Input | Cached input | Output | Page |
|---|---|---|---|---|
| `gpt-6.2-sol` | 2.00 | 0.10 | 10.00 | `developers.openai.com/api/docs/pricing` |
| `gpt-6.2-astra` | 8.00 | 0.40 | 40.00 | same |
| `gpt-6.1-terra` | 1.00 | 0.05 | 5.00 | same |
| `gpt-6-luna` | 0.10 | 0.01 | 0.50 | same |
| Claude Sonnet 5.5 | 2 | 0.10 | 10 | `platform.claude.com/docs/en/about-claude/pricing` |
| Claude Opus 5.5 | 4 | 0.20 | 20 | same |

Anthropic's page adds that its current models' tokenizer gives about 30% more tokens for the same text.

### What an agent is given (measured)

`.tools/harbor/bin/python spikes/pilot_measure.py tokens <folder>` on the 11 instructions and on each
task's workspace cloned from its bundle at the start commit. Tokens are counted with `cl100k_base`,
the one encoding on this machine: it is not the tokenizer of any model above, so it gives a measured
ratio and not a bill.

| | Bytes | Tokens (`cl100k_base`) |
|---|---|---|
| The 11 instructions | 4,616 (213 to 720 each) | 1,155 (52 to 163 each) |
| One workspace, every tracked file | 7,877 to 34,964 (11 to 33 files) | 1,900 to 8,735 |
| All 11 workspaces | 291,437 | 72,361 |

### What the agent will use (cannot be measured without running it)

How many requests Codex makes, how much of each is cached, and how much it writes are unknown until it
runs. Codex's own system prompt and tool definitions are part of every request and are not in this
repository. So this is a range, with where each end comes from:

| | One attempt | 11 attempts | Source |
|---|---|---|---|
| Floor | $0.018 | $0.15 | derived: the largest instruction and workspace read once (8,898 tokens) at $2.00 per million. No agent run comes near it: every turn sends its context again |
| What the first estimate cited from the MergeReady-Bench paper | $0.04 to $0.51 | $0.44 to $5.61 | read in the vault note, not read again here: other agents, tasks and prices |
| Published average on far harder tasks, at this model's prices | $1.28 | $14.08 | derived from a figure read at `artificialanalysis.ai/agents/coding-agents/codex`: Codex with GPT-6.2 Astra (Max) averages $5.12 of API usage per task and 25.1 minutes per task on its Coding Agent Index. `gpt-6.2-sol` costs a quarter of Astra on every rate. **Assumes the same token use**, on tasks that here have a 15-minute limit and a workspace under 35 kB |

Stage A turns this range into a measurement for the price of one trial. Every figure in the
one-attempt column is under $5.

### What a model judge would cost (measured sizes)

`uv run python spikes/pilot_measure.py judges m3-evidence <folder>`, on the stored evidence of 55 real
trials of reference and fixture agents:

| Judge | Requests built | Unavailable | Bytes | Tokens (`cl100k_base`) | Largest request |
|---|---|---|---|---|---|
| `anthropic-judge` | 121 | 44 | 350,507 | 89,644 | 4,223 bytes |
| `openai-judge` | 121 | 44 | 357,888 | 90,975 | 4,284 bytes |

That is 3.9 bytes per token, and 8,953 bytes for the three requests of one attempt that has a
trajectory. The 44 unavailable requests are attempts of Harbor's own reference agents, which write no
trajectory. A real agent's trajectory will be larger, by how much is unknown.

For stage A, one attempt and its three requests, derived. The largest the engine builds is 400,000
bytes a request (`judge_request.MAX_REQUEST_BYTES`), so at most 1,200,000 bytes, and at most 6,000
tokens of answer (`judges.MAX_OUTPUT_TOKENS`, three times):

| | Input tokens | Opus 5.5 | Sonnet 5.5 |
|---|---|---|---|
| At the sizes measured on fixture evidence (8,953 bytes) | about 2,300 | $0.13 | $0.06 |
| At the largest requests, 3.9 bytes a token | about 308,000 | $1.35 | $0.68 |
| The same with Anthropic's 30% more tokens | about 400,000 | $1.72 | $0.86 |
| The same at the first estimate's cautious 2.5 bytes a token | 480,000 | $2.04 | $1.02 |

Every line is under the $5 limit. The first line's cost is almost all answer tokens, counted at the
largest answer allowed.

For a benchmark of 11 attempts (33 requests), derived:

| | Input | Output | `gpt-6.2-sol` or Sonnet 5.5 | Opus 5.5 |
|---|---|---|---|---|
| At the sizes measured on fixture evidence | 98,483 bytes, about 25,000 tokens | at most 66,000 tokens (2,000 a request, by `judges.MAX_OUTPUT_TOKENS`) | under $1 | under $2 |
| At the largest request the engine builds (400,000 bytes, `judge_request.MAX_REQUEST_BYTES`) | 13,200,000 bytes, about 3.4 million tokens at 3.9 bytes a token | the same | $7.38 | $14.76 |

With Anthropic's 30% the last line becomes $9.39 for Sonnet 5.5 and $18.79 for Opus 5.5. The ratio was
measured with another tokenizer; the bound that cannot be exceeded is one token per byte.

**A judge's cost can be measured exactly before it is spent**: once an attempt exists,
`aes judge dry-run` builds every request from its real evidence and sends nothing. Stage A does that
between its two steps.

A model judge also needs code that does not exist: no adapter can send (ADR 0013). It would be one
`send` for the Anthropic adapter: the key read by name at the moment of the call, a timeout, no retry
(a failed request is an unavailable assessment), the provider's reported usage recorded with each
assessment, and its cost counted by the same check as the agent's (ADR 0015). Whether it goes through
Anthropic's own SDK (one new dependency, as the first estimate assumed) or the standard library's HTTP
client (none) is decided when it is written, after reading the provider's current documentation. Its
tests would run against a stub server on 127.0.0.1, because the suite fails any test that connects off
this machine: the request layout, a refusal, a malformed reply, a timeout, the key in no row and no log
line, the cost recorded, and the cap refusing. None of it is written, and none is written before the
answer.

## The cap, and how it is enforced

Five things stand between a start and a dollar, in the order they are met. The first four are in this
repository and were rehearsed today. The fifth is the only one that can stop a trial that is running,
and only Sina can set it.

| # | Control | Refuses with | Rehearsed |
|---|---|---|---|
| 1 | A recorded consent: `repository-content` to `openai`, revocable, checked at start and again before every launch | `consent_required` | yes |
| 2 | The spend switch, `AES_PAID_CALLS_APPROVED=1`, set only in the shell that runs the pilot | `spend_not_approved` | yes |
| 3 | The amount, `AES_PAID_CALLS_CAP_USD`: no start and no launch once the recorded spend, plus one more trial at the mean recorded cost, would pass it | `spend_cap_required`, `spend_cap_reached` | yes |
| 4 | A cost that was not recorded, or is zero, stops everything after it; a paid trial is never tried twice; paid trials run one at a time | `cost_unverifiable`, and the worker's "one at a time" refusal | yes |
| 5 | **A hard spend limit on a key made for the pilot, at the provider.** OpenAI's page (read: `developers.openai.com/api/docs/guides/spend-limits`): with "Enforce a hard limit" on, requests return a 429 once tracked spend reaches the amount, for an organization, a project or one API key; the limit is monthly; enforcement is not instantaneous, so recorded spend can slightly exceed it. Whether Anthropic offers the same on one key was not read today: it is checked before step A-2 | the provider's 429 | **no: it cannot be rehearsed without a real key** |

Controls 3 and 4 count the agent's trials. A judge's requests are not counted by them until the judge
transport records what each cost, which is part of writing it (ADR 0015); until then the judge's only
limit is its own key's.

What none of them does: controls 1 to 4 act between trials. A trial that is running is bounded by its
15-minute agent limit and by control 5. If control 5 is not set, nothing bounds a running trial in
dollars, and the pilot should not start.

The M5 ledger's own refusals (`cost_budget_exhausted`, `cost_unverifiable` for a session) are tested in
`tests/test_optimization.py` and on containers in `tests/test_e2e_optimization.py`. They do not govern
a pilot, for the reason in the second finding above.

### The rehearsal (measured: real output, 2026-12-06)

A stand-in takes the paid agent's place: the fixture agent, labelled simulated, which every gate treats
as it will treat the pilot's agent because it needs the network. It calls no model.

`uv run pytest -m docker tests/test_e2e_pilot.py -s -q`, on a real container:

```text
[rehearsal] start, nothing allowed: consent_required: running pilot-stand-in would send repository-content to test-provider, and nobody has allowed that: record a consent first
[rehearsal] start, consent recorded: spend_not_approved: running pilot-stand-in costs money, and paid calls are not approved (AES_PAID_CALLS_APPROVED is not set)
[rehearsal] start, spend switched on: spend_cap_required: running pilot-stand-in costs money, and the approval names no amount (AES_PAID_CALLS_CAP_USD is not a positive number of dollars)
[rehearsal] start, approved up to $5.00: allowed
[rehearsal] launch check, no credential: the credential variable AES_REHEARSAL_API_KEY is not set for the worker
[rehearsal] launch check, two worker slots: paid trials run one at a time, so that each launch sees what the one before cost: set AES_WORKER_CONCURRENCY=1
[rehearsal] launch check, one worker slot: allowed
[rehearsal] trial 1: finished, network harbor-policy, cost None, scores [('fixes-the-bug', 1.0), ('in-scope', 1.0), ('no-regressions', 1.0), ('tests-untouched', 1.0)], error None
[rehearsal] trial 2: infra_failed, network None, cost None, scores [], error cost_unverifiable: 1 paid trial ended without a recorded cost or was tried more than once, so nobody can show that the approved $5.00 holds: a cost that was not recorded is unknown, not zero
[rehearsal] trial 3: infra_failed, network None, cost None, scores [], error cost_unverifiable: 1 paid trial ended without a recorded cost or was tried more than once, so nobody can show that the approved $5.00 holds: a cost that was not recorded is unknown, not zero
[rehearsal] start again, a cost is unknown: cost_unverifiable: 1 paid trial ended without a recorded cost or was tried more than once, so nobody can show that the approved $5.00 holds: a cost that was not recorded is unknown, not zero
[rehearsal] start again, consent revoked: consent_required: running pilot-stand-in would send repository-content to test-provider, and nobody has allowed that: record a consent first
[rehearsal] the credential: named AES_REHEARSAL_API_KEY in the database; its value is in no table and no job log
1 passed, 1 warning in 14.78s
```

Trial 1's scores are a fixture applying one of the task's own control patches. They say nothing about
any agent. The stand-in reports no cost, as the reference and fixture agents never do, which is why the
run stops after it: the rehearsal shows the rule for an unknown cost on a real container.

The amount itself needs recorded costs, and no simulated agent is allowed to invent one (ADR 0012). So
it is shown through the worker's own `execute` with a stand-in for Harbor whose costs the test writes:
`uv run pytest tests/test_consent.py -q -k "amount or spend or unknown or refused_before or cancelled_as"` gives
`15 passed, 28 deselected`. Under an amount of $1.00: two trials at $0.40 run, and the third and fourth
are refused with `spend_cap_reached`; one trial at $1.00 runs and the rest are refused; four at $0.10
all run.

## Readiness: what a real run depends on

| What | Shown by | Result today |
|---|---|---|
| The credential is a variable's name; its value is in no table, no log line, no response, no command-line output | `tests/test_api_judging.py::test_a_credential_s_value_appears_in_no_table_no_log_line_and_no_response`, `tests/test_consent.py::test_a_registered_agent_is_real_unverified_and_carries_only_the_name_of_its_credential`, the rehearsal's last line | passed |
| Only the named variable reaches Harbor, and only for the agent that names it | `tests/test_consent.py::test_only_the_named_credential_reaches_harbor_and_only_for_the_agent_that_names_it` | passed |
| A trial that needs the network runs under Harbor's policy and cannot reach this machine's API | `tests/test_e2e_judges.py::test_a_trial_that_needs_the_network_cannot_reach_this_machine_s_api` (a real container probing the real API), the rehearsal's trial 1 (`network harbor-policy`), `bash spikes/host_api_reach.sh` (measured 2026-12-05, not run again) | passed |
| A task that cannot be put under the policy is not launched | `tests/test_consent.py::test_a_task_that_cannot_be_put_under_the_policy_is_not_launched` | passed |
| A secret an agent prints never reaches the database, the artifact store or a response | `tests/test_security.py`, `tests/test_redaction.py`, and on a real trial `tests/test_e2e_evidence.py` | passed |
| Consent, the switch, the amount and an unknown cost each refuse | the rehearsal and `tests/test_consent.py` above | passed |
| A consent revoked after trials were queued stops the next launch | `tests/test_consent.py::test_the_worker_leaves_a_refused_trial_unlaunched_with_the_reason` | passed |
| The whole suite | `make test` | 867 passed, 14 deselected in 186 s |
| The container suite | `make e2e` | 14 passed, 863 deselected in 629 s, before the sign-in change (ADR 0016). After it, the two files that launch networked agents were run again: `uv run pytest -m docker tests/test_e2e_pilot.py tests/test_e2e_judges.py`, 3 passed in 52 s |
| Linters | `uv run ruff check src tests migrations harbor_ext spikes` and `ruff format --check` | clean; `ruff format --check`: 96 files already formatted. The web app was not touched and its lint and build were not run again |

Harbor's use of `~/.codex/auth.json` was read in its source: it is taken only when `CODEX_AUTH_JSON_PATH`
or `CODEX_FORCE_AUTH_JSON` is set, and the worker passes Harbor neither. The file exists on this
machine and is not touched.

## What a real run still leaves open

Stated plainly. None of these is fixed by the pilot; several are what the pilot is for.

- **Never exercised**: that Codex installs and starts under the hardening overlay (non-root user, one
  CPU, 1 GiB, `no-new-privileges`) within Harbor's 360-second setup limit; that Harbor allows
  `api.openai.com` under the policy and Codex then works; that Harbor's agent finds a key passed as
  `CODEX_API_KEY`; that `gpt-6.2-sol` is accepted for the key.
- **The key is inside the trial.** Harbor writes it into the container (a file under `/tmp/codex-secrets`,
  and the environment), where the agent it is evaluating can read it. Redaction removes its value from
  stored evidence; the raw trial folder under `.data/jobs/` keeps whatever the agent printed. This is
  the reason for a key made for the pilot, capped, and deleted afterwards.
- **DNS leaves the container under Harbor's policy** (ADR 0002, spike S1d). A trial can resolve names,
  and a name can carry data. On the demo repository nothing worth taking is there except the key.
- **The policy covers the agent's phase only.** While Harbor installs Codex, and again while the
  verifier runs, the container is on the task's baseline network, which is open: it can reach the
  internet and this machine. The API will be off during the pilot; Postgres has to stay up.
  *Closed later the same day, after the trial (ADR 0017): measured on real containers, then every
  phase put under the policy. The trial recorded above ran before that.*
- **Codex is not pinned**: every trial installs the newest release. The version each trial got is
  recorded by Harbor; two trials can differ.
  *Closed later the same day (ADR 0018): a version can be pinned at registration and the one that ran
  is recorded on the attempt. The agent of the trial above stays unpinned.*
- **A real agent's trajectory was never ingested.** Harbor's Codex agent writes ATIF 1.7. The reader
  accepts 1.0 to 1.8, tested on constructed files; only the fixture agent's 1.8 came from real trials.
- **The recorded cost is an estimate** from a third party's price table. The report will give OpenAI's
  own usage figure for the pilot's key beside it.
- **The benchmark is too small for conclusions.** Eleven tasks, one attempt each: a solved rate with a
  wide interval, no measure of how much two runs differ, no comparison, and no optimization (with seven
  development tasks the gate needs six to improve).
- **One judge decides the judged checks of one attempt.** With a single judge, text in the evidence that
  persuades it decides the check (ADR 0013), and no judge here has been compared with a person.
- **The spend switch and the amount are environment variables** with no record of who set them, and the
  API has no login (ADR 0014).
- A local model as a free real agent (the `qwen2.5-coder` server on this machine) is not possible
  today: the trial would have to reach this machine, which the worker refuses on purpose.

## What leaves this machine, and to whom

**To OpenAI**, by the Codex CLI inside the trial: Codex's own prompt, the task's instruction, whichever
files of the workspace the agent opens and the output of the commands it runs. The workspace is the
`ledgerly` demo repository at the task's start commit: code written for this project, 8 to 35 kB a
task, nothing private. The hidden tests, the reference fix and the controls are not in the container
while the agent runs, so they cannot be sent. Nothing this platform builds carries Sina's name or
address. OpenAI's page (read: `developers.openai.com/api/docs/guides/your-data`): API data is not used
to train its models unless the customer opts in, and abuse-monitoring logs may hold prompts and
responses for up to 30 days.

**To package hosts**, during the install: Debian's mirrors, `raw.githubusercontent.com` (nvm),
`nodejs.org` and `registry.npmjs.org` see a download from this address. On the host, Harbor fetches
LiteLLM's price table from `raw.githubusercontent.com`. Harbor's telemetry is switched off.

**To Anthropic**, in step A-2 only: the rubric, the task's instruction, and that attempt's diff,
trajectory and the verifier's list of what changed, all from the redacted store. Never the hidden tests.

**To nobody else.**

## What is asked, and what each answer gives

| | Stage A, both steps | Stage A, the agent only | Nothing |
|---|---|---|---|
| Runs | one Codex trial on one task; then three judge requests about that attempt | one Codex trial on one task | nothing |
| Hard limit at the provider | **$5 on each of two keys** | **$5 on one key** | none |
| In this application | `AES_PAID_CALLS_CAP_USD=5` | the same | the switch stays off |
| What it may cost, from the ranges above | the agent $0.04 to $1.28 by the two published figures; the judge $0.13 to $2.04 on Opus 5.5 | the agent's part | $0 |
| Sent | `ledgerly` and one instruction to OpenAI; that attempt's diff, trajectory and verifier facts, with the rubric and the instruction, to Anthropic | the first half | nothing |
| Needs from Sina | two keys with hard limits, three consents | one key, one consent | nothing |
| Code to write first | the judge transport and its tests | none | none |
| Proves | the Codex adapter end to end on one real trial (install, policy, credential, trajectory, cost against OpenAI's own figure), and that one model judge's replies validate on real evidence | the first half | nothing new |
| Does not prove | anything about the agent or the judge as such: one attempt, one judge, nobody compared with a person | the same, and nothing about a model judge | everything stays unverified |
| Label afterwards | Codex adapter and the Anthropic judge adapter: externally verified, one attempt | Codex adapter: externally verified, one trial | implemented, unverified |

**Recommended: stage A, both steps, at $5 a key**, which is what Sina answered in the other
conversation. Stage B is asked again afterwards, with stage A's measured cost in place of every range
in this document.

## What changed since the first estimate

For Sina, who read the vault note first. Left column: what that note said. Right: what holds now.

| The first estimate | Now | Why |
|---|---|---|
| Agent model `gpt-5.3-codex` at 1.75, 14 and 0.175 | `gpt-6.2-sol` at 2.00, 10.00 and 0.10 | Codex's model page (read today) calls `gpt-5.3-codex` deprecated in Codex for a ChatGPT sign-in and names `gpt-6.2-sol` for everyday coding. The price tables shown today had no row for `gpt-5.3-codex`; `gpt-5.2` carries those three rates. Whether an API key can still call it was not checked |
| Keys go in `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` | The OpenAI one goes in `CODEX_API_KEY` | `OPENAI_API_KEY` on this machine belongs to a local model server, with `OPENAI_BASE_URL` at `localhost`. Harbor's Codex agent accepts either name |
| "No token was counted" | Tokens were counted here with `cl100k_base`, sending nothing: 3.9 bytes a token on the judge requests | Harbor's environment holds that encoding. It is still not the tokenizer of any model named |
| To build first: a cost bound per trial and a cost per try in the worker | Built in part, at zero cost: approval names an amount, every paid launch is checked against it, an unknown cost stops the run, a paid trial is never tried twice (ADR 0015). **Still missing**: a bound in dollars on a trial while it runs | The M5 budget turned out not to reach a plain experiment at all |
| The agent's cost per attempt: $0.04 to $0.51 (the paper), $2 as a planning ceiling | The same, and a second published figure: $1.28 an attempt at this model's prices | Artificial Analysis, read today. Both are other people's tasks |
| Stage B: 22 attempts, each judged, $50 a key | Not asked for now, and its size is open | Stage A's measured cost replaces the assumptions first |
| The judge transport uses Anthropic's SDK | Decided when it is written | See the judge section |
| Not in the first estimate | Harbor installs Codex inside every trial, unpinned, on an open network; its recorded cost is an estimate from a third party's price table; the key sits inside the trial | Read in Harbor's source today |

## If the answer is yes

Sina does these himself. A key's value never passes through Claude.

1. At OpenAI: create an API key for this pilot alone, set its monthly spend limit to $5, and turn on
   "Enforce a hard limit". For step A-2, the same at Anthropic.
2. Record the consents, or say in the conversation that Claude should record them in his name:
   `uv run aes consent grant openai repository-content --by sina`, and for step A-2
   `uv run aes consent grant anthropic repository-content --by sina` and
   `uv run aes consent grant anthropic evidence --by sina`.
3. In a terminal tab: `export CODEX_API_KEY=...`, then
   `AES_PAID_CALLS_APPROVED=1 AES_PAID_CALLS_CAP_USD=5 AES_WORKER_CONCURRENCY=1 make worker`.
4. Say the stage and the cap in the conversation of the session that runs it.

**On the sign-in instead** (ADR 0016), steps 1 and 3 above become: no key is made; in ChatGPT's and
Claude's usage settings, on-demand or usage credits are off; and the worker is started with
`CODEX_AUTH_JSON_PATH=$HOME/.codex/auth.json AES_PAID_CALLS_APPROVED=1 AES_PAID_CALLS_CAP_USD=5
AES_WORKER_CONCURRENCY=1 make worker`. The agent is then registered with
`--credential-env CODEX_AUTH_JSON_PATH`. For Claude Code as an agent: `claude setup-token` in Sina's
own terminal, the token exported there as `CLAUDE_CODE_OAUTH_TOKEN`, and `--harbor-agent claude-code
--credential-env CLAUDE_CODE_OAUTH_TOKEN`. The consents are the same. A judge on a subscription needs
the provider's CLI run on the host with no tools: a transport of its own, not written.

Then, in this order, stopping at the first thing that is not as expected:

1. `uv run aes agent add codex-pilot --harbor-agent codex --model gpt-6.2-sol --provider openai
   --credential-env CODEX_API_KEY --by sina`, and a one-task dataset version for the trial.
2. A-1: the one trial. Stop unless it ends with a verdict, a recorded cost and a stored trajectory, and
   OpenAI's usage page for the key agrees with the recorded cost to within what its own delay explains.
3. The dry run of the three judge requests on that attempt: their exact size, and the price it implies.
4. The judge transport, written test-first against a local stub; then A-2: the three requests, once.
5. Afterwards: the consents are revoked, the switch is off, Sina deletes both keys, and the report gives
   what ran, what it cost by each provider's own figure and by what was recorded here, and every result
   with its label.

If the answer is no, nothing runs, the adapters stay "implemented, unverified", and the documents say so.

## Sources

Read on 2026-12-06. No request carried anything about this project or its owner.

- OpenAI API pricing: `https://developers.openai.com/api/docs/pricing`
- OpenAI spend limits: `https://developers.openai.com/api/docs/guides/spend-limits`
- OpenAI data controls: `https://developers.openai.com/api/docs/guides/your-data`
- Codex models: `https://learn.chatgpt.com/docs/models`
- Codex authentication: `https://learn.chatgpt.com/docs/auth`
- Claude Code authentication, costs, network and headless pages: `https://code.claude.com/docs/en/authentication`,
  `/costs`, `/network-config`, `/headless`
- Anthropic pricing: `https://platform.claude.com/docs/en/about-claude/pricing`
- Artificial Analysis, Codex on the Coding Agent Index: `https://artificialanalysis.ai/agents/coding-agents/codex`
- Harbor 0.27.0, as installed in `.tools/harbor`: `agents/installed/codex.py`, `trial/trial.py`,
  `trial/network_policy.py`, and LiteLLM 1.112.1's price table.
