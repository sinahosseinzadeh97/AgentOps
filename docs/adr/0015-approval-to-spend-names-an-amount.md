# ADR 0015: Approval to spend names an amount, and every paid launch is held to it

Date: 2026-12-06. Status: accepted.

## Context

The cost gate asked how a pilot's cap is enforced. Reading the code for the answer found three gaps.

- **The cost budget of ADR 0012 does not reach a pilot.** It belongs to an optimization session, and a
  session needs an agent that reads an instruction file. A registered model-backed agent reads none
  (`agent_takes_no_instructions`), and the demo benchmark is too small to optimise on anyway. A pilot is
  a plain experiment, and a plain experiment had no cost limit at all: consent, and a switch.
- **The switch of ADR 0014 had no amount.** Once on, nothing in the application said how much.
- **The worker could spend blind.** It tries a trial without a verdict up to three times and keeps only
  the last try's cost, and with two slots it launches a second trial before the first recorded anything.

## Decision

1. **Approval to spend is the switch and an amount**: `AES_PAID_CALLS_APPROVED=1` and
   `AES_PAID_CALLS_CAP_USD`. Without a positive amount that can be read, nothing paid starts
   (`spend_cap_required`).
2. **Every paid start and every paid launch is checked against the amount** (`consent.require_within_cap`,
   called from `clear_agent`, so `start_experiment` and the worker both pass it). It reads what the
   trials of every agent that can reach a model recorded, in every experiment:
   - a trial that ended without a recorded cost, or with a cost of zero, or was tried more than once,
     makes the total unknown, and nothing paid is launched after it (`cost_unverifiable`). This is
     decision 16 of ADR 0012, moved to where a plain experiment passes;
   - a recorded total at the amount, or one more trial at the mean recorded cost over it, refuses
     (`spend_cap_reached`).
3. **A trial spent something if it was launched**, which is when it records a network mode. One refused
   before launch spent nothing and is not counted as unknown.
4. **Paid trials run one at a time.** The worker refuses a paid trial when it has more than one slot,
   so that each launch sees what the one before cost.
5. **A refused trial ends `infra_failed`** with the rule as its error, and is not tried again. So a paid
   trial is never retried: its second try is refused, and so is every paid trial after it.

## Consequences

- The amount is for this installation, not for one experiment: the stages of a pilot share it.
- **It is not a ceiling. The provider's own spend limit on the key is.** The check stops between
  trials, never inside one, and one trial dearer than the mean can pass the amount before the next
  check sees it. What bounds a running trial is its timeout (900 seconds on the demo tasks) and that
  limit. A pilot depends on the limit being set, and the application cannot check that it is.
- **It errs towards stopping.** A trial cancelled in the instant before its launch, or one whose launch
  raised, counts as unknown although it spent nothing, and so does every trial a person cancels while
  it runs.
- **The first paid trial has nothing to project from.** A one-task experiment first is how a pilot
  bounds that.
- **The recorded cost is Harbor's estimate, not the bill.** Harbor multiplies the token counts the
  provider reported by a price table from LiteLLM, fetched when it runs. A model that table does not
  know records no cost, and the run then stops after one trial. A report gives the provider's own
  figure beside it.
- After a stop for an unknown cost nothing paid runs again in this database. There is no way to enter a
  cost by hand. Continuing takes a person's decision and a change, on purpose.
- The amount is an environment variable, like the switch: it has no record of who set it (ADR 0014).
- The settings endpoint and page still show only the switch, not the amount or what is recorded as
  spent. Not built.
- **A model judge is not covered yet.** No judge adapter can send. One that is given a transport must
  record what each request cost and be counted by this same check before it may send anything.

## How it was checked

`tests/test_consent.py`, through the worker's own `execute` with a stand-in for Harbor whose outcomes
the test names: an amount that cannot be read; two trials at $0.40 under an amount of $1.00, after which
the third and fourth are not launched; one trial that reaches the amount; four cheap ones that all run;
a trial without a cost, and one with a cost of zero; a trial without a verdict, whose second try is
refused; a trial cancelled as it starts; a trial refused before launch, which blocks nothing; an agent
without a model, which is never held. Each failed before the change. A read-only reviewer then read the
change for ways to spend past the amount and found none; a cost of zero counting as recorded, and the
amount reaching the check as an argument instead of being read again, came from that review. `tests/test_e2e_pilot.py` runs the sequence on a real container with a stand-in agent that
spends nothing: every gate refuses in turn, one trial runs under Harbor's network policy, and because
it recorded no cost the next two are not launched.

## Alternatives

- **Run the pilot as an optimization session, to use its ledger.** Rejected: it needs the agent to take
  an instruction file, it covers the development split only, and the ledger too stops between
  experiments and not within one.
- **A cost limit per experiment**, as a column. Rejected: the approval is one number for the whole
  pilot, its stages must share it, and no migration is needed this way.
- **Rely on the provider's limit alone.** Rejected: it lives outside this repository, the provider says
  recorded spend can slightly exceed it, and it says nothing when a cost goes unrecorded.
- **Count a trial refused before launch as unknown.** Rejected: a missing credential variable would then
  block every later paid trial for good.
- **Retry paid trials and keep a cost per try.** Needs a table of tries. Not needed for one attempt per
  task; it is the first thing to build before paid runs with retries.
