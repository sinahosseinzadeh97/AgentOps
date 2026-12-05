# ADR 0014: Nothing leaves this machine without consent, nothing is spent without approval, and a credential is only ever a name

Date: 2026-12-05. Status: accepted.

## Context

Until M6 nothing here could reach a model, so three questions had no answer in code: who allowed
repository content to be sent to a provider, who allowed money to be spent, and where a credential
lives. M6 registers model-backed agents and judges, so each needs an answer before the first of them
runs. A fourth came from a measurement (`spikes/host_api_reach.sh`, 2026-12-05, three real trials):

| Network mode of a trial's agent phase | Can it reach this machine's API? |
|---|---|
| none set (`public`) | **Yes.** `host.docker.internal` answers once the request carries the `Host` header the API expects |
| Harbor `no-network` | No |
| Harbor `allowlist` (two model hosts) | No |

The API has no login, serves verifier output and accepts writes. And the worker set no mode at all for
an agent that needs the network, while recording `harbor-policy`: the record claimed an enforcement
that was not applied. No real agent had run, so nothing was exposed; the first one would have been.

## Decision

1. **Consent to a data flow is a record** (`consent.py`, table `consent`): one named person allows one
   class of data (`repository-content`, or `evidence`) to go to one named provider. It is revoked, never
   deleted, and a revoked consent stays revoked: allowing the flow again is a new record. The database
   holds this, and writes every grant and revocation to the audit log itself.
2. **Approval to spend is a separate switch** (`AES_PAID_CALLS_APPROVED=1`, off by default). Consent
   says where data may go and says nothing about money.
3. **Both are checked in the service, before anything is built or queued**, and each refusal's code is
   the rule: `provider_unknown`, `consent_required`, `spend_not_approved`. `experiments.start_experiment`
   checks every run's agent, so the API, the command line and the optimization loop cannot go round it.
   The worker checks again before each launch, because a consent can be revoked after trials were
   queued. A judge is checked in `judging.clear` before a request exists.
4. **What an agent is labelled does not decide it.** An agent of kind `real`, or with a model, or with a
   network needs both, the same test the optimization loop's cost budget uses.
5. **A credential is the name of an environment variable** (`agent_config.credential_env`, a judge's
   `credential_env`). The value is never stored. The worker reads it when it launches a trial and hands
   that one variable to Harbor; everything else in Harbor's environment stays scrubbed. The name must
   read as a credential (KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL, AUTH), because redaction removes the
   values of exactly such variables from stored evidence. The API never reads the variable.
6. **A registered agent names one of Harbor's own agents**, never `module:Class`: an import path is code
   Harbor would load on the host. It is recorded as `real` and `unverified`, and the registry shows what
   was actually run here as a count of graded trials, not as a label.
7. **An agent that needs the network runs under Harbor's network policy.** The worker gives Harbor a
   copy of the stored task whose agent phase is `no-network` (`worker.restricted_task`); Harbor then
   allows the agent's own inference host and nothing else. The stored task is untouched and its digest
   is still checked first. No other policy is accepted: a task that declares one of its own (an
   allow-list could name this machine), that sets a policy per step, or whose configuration cannot take
   the line, is not launched. `network_enforcement` now records what is applied.

## Consequences

- No real agent and no model judge can start today: each is refused by a named rule, and the last of
  them (`judge_unverified`) holds whatever is allowed, because no adapter can send.
- A container test proves decision 7 on the worker's own command: the probe that reaches the API on an
  open network is blocked. It was measured with the fixture agent. That Harbor allows a real agent's
  inference host and that the agent then works is **unverified** until a real agent runs.
- Passing the named credential to Harbor is tested up to the subprocess environment. That Harbor's
  agents then find it is unverified for the same reason.
- **Still open: anything on this machine that is not a browser can call the API**, as before (threat
  model). The policy above keeps a trial away from it; it adds no login. DNS still resolves under
  Harbor's policy (ADR 0002).
- A refusal is not written to the audit log: a refused request leaves no row. The audit log holds what
  people decided, not what was attempted.
- **A name in the audit log is a claim, not an identity.** The API has no login, so `human` as the
  source of a score means "written through the override endpoint", and an actor is whatever name was
  typed. What keeps the evaluated agent from typing one is that no trial can reach the API.
- A consent names a provider as a label. Nothing ties the label to the agent's real destination, and any
  variable whose name reads as a credential can be named as an agent's: registering is the operator's act.
- The spend switch is an environment variable, so it is set per process and has no record of who set it.
  The cost gate after M6 is where that decision is made; a recorded approval can replace the variable then.

## Alternatives

- **One permission for data and money.** Rejected: revoking consent must not need a spending decision,
  and approving a budget must not silently allow a new provider.
- **Store credentials encrypted.** Rejected: a local tool would hold the key beside the secret. The
  environment is where the provider's own tools already expect it.
- **Declare the network mode in every task.** Rejected: it changes every task's digest and its validation
  evidence, and the mode is a property of the agent that runs, not of the task.
- **A token on the API.** Not built: the page would have to be given it, and a container that reaches the
  API reaches the page's server too. Keeping trials off the host is the control that holds.
