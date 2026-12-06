# ADR 0016: An agent may run on its CLI's own login instead of an API key

Date: 2026-12-06. Status: accepted. One trial has run on it (Codex, the same day).

## Context

Sina asked that someone who already has Codex or Claude Code should be able to use it as it is, without
handing over an API key. Both tools can be signed in with a subscription instead of a key, and Harbor
0.27.0 supports both (read in its source, never exercised here):

- **Claude Code** takes a subscription token in the variable `CLAUDE_CODE_OAUTH_TOKEN`, which
  `claude setup-token` prints. Anthropic documents it for "CI pipelines and scripts where browser login
  isn't available": it lasts one year and needs a paid plan (read: `code.claude.com/docs/en/authentication`).
- **Codex** signed in with ChatGPT keeps its login in a file, `~/.codex/auth.json`. Harbor copies that
  file into the trial when it is given the file's path in `CODEX_AUTH_JSON_PATH`.

ADR 0014 holds that a credential is only ever the name of an environment variable. Both cases fit that
as it stands: each is a variable with a name. What the variable holds is new.

## Decision

1. **A registered agent may name one of these two variables as its credential.** Nothing in the registry
   changes: `aes agent add ... --credential-env CLAUDE_CODE_OAUTH_TOKEN`, or `CODEX_AUTH_JSON_PATH`.
   The worker still hands Harbor that one variable and nothing else.
2. **For Claude Code the worker also sets `CLAUDE_FORCE_OAUTH=1`.** Claude Code uses an API key before
   its subscription token when both are present. No key is passed, and the flag says which is meant.
3. **For Codex the worker opens two hosts in the agent's phase**, `chatgpt.com` and `auth.openai.com`,
   through Harbor's own `--allow-agent-host`. A ChatGPT sign-in does not talk to `api.openai.com`, and
   Harbor does not know to allow these. The list is fixed in code. A task still cannot name a host.
4. **A login file that is not there refuses the trial before launch**, like a variable that is not set.
5. **The tokens in a login file are values the worker knows.** `redaction.credential_values` reads the
   file the variable names and gives every long string in it to redaction, so a token the agent prints
   is removed from stored evidence like a key would be. The file is read and kept nowhere.
6. **Consent, the spend switch and the amount are unchanged**, and all three still apply. Repository
   content still leaves this machine, to the same provider.

## Consequences

- **No API bill, and no dollar limit at the provider.** Usage counts against the subscription's own
  limits. The hard spend limit on a key, which ADR 0015 calls the only ceiling, does not exist here.
  What bounds a run is the plan's usage window, and whatever the account allows beyond it: on-demand
  credits at OpenAI and usage credits at Anthropic must be off for "no bill" to be true.
- **The cost that is recorded is not money.** Harbor still prices the tokens at API rates. For a
  subscription that is what the run would have cost on a key. The amount of ADR 0015 then caps that
  figure, which is still a useful brake on how much of the plan one run may use.
- **Codex's login file is the account, inside the trial.** OpenAI's page says to treat it like a
  password (read: `learn.chatgpt.com/docs/auth`). Harbor copies it into the container, where the agent
  and any code of the repository the agent runs can read it, and under Harbor's network policy DNS
  still leaves the container (ADR 0002). A key can be made for one run, capped and deleted; a login
  cannot. **So this mode is for repositories the account's owner trusts.** For a repository from
  somebody else, a capped API key is the safer credential. Nothing here can check which is the case.
- **OpenAI recommends an API key for programmatic use** ("Use API key authentication for programmatic
  Codex CLI workflows, such as CI/CD jobs", same page), and offers access tokens for automation only to
  Enterprise workspaces. Running one's own evaluation on one's own sign-in is the owner's decision; this
  record does not make it for him.
- **Codex may refresh its tokens inside the trial.** If that replaces the refresh token, the copy on the
  host goes stale and the owner's own Codex asks him to sign in again. Not verified.
- **Different terms for the data.** With a ChatGPT sign-in, usage follows the ChatGPT workspace's
  retention and data settings, not the API organization's (same page). Whether content may be used to
  improve models is then the account's own setting.
- **Unverified until a real run**: that the two hosts are enough for Codex signed in with ChatGPT, that
  Claude Code needs no host beyond `api.anthropic.com` with an environment token (Anthropic lists
  `claude.ai` and `platform.claude.com` for sign-in and token refresh), and that Harbor's agents accept
  these credentials under the hardening overlay.
- A model judge is not covered. A judge on a subscription would be the provider's CLI run on the host
  with no tools, which is a transport of its own and is not written.

## How it was checked

`tests/test_consent.py`: the path reaches Harbor's environment and no token does; the two hosts are on
the command line for a login and absent for a key; Claude Code's token goes by name with the flag, and
an API key in the worker's environment does not go; a missing login file refuses before launch.
`tests/test_redaction.py`: every long string of a login file is a known value and is removed from text;
a file that is missing, not JSON, or a folder gives nothing and raises nothing. Each failed first.
No test runs a real agent, and none can: the suite fails any test that connects off this machine.

## What the first run showed

One Codex trial ran on a ChatGPT sign-in on 2026-12-06 (`docs/PILOT-GATE.md`). The two hosts were
enough. Harbor accepted the login by the variable's name. After the trial no token of the login file
was in the database, the stored evidence or the job's log; the raw trial folder held the account id in
Codex's own session log, and no token. The host's Codex was still signed in afterwards. Claude Code on
its subscription token has not run.

## Alternatives

- **Keep API keys only.** Rejected by the owner: it asks for a key from someone who already pays for a
  sign-in.
- **Copy the login file ourselves, or mount it.** Rejected: Harbor already does it, and a mount would
  let a trial change the host's copy.
- **A new column for how an agent signs in.** Not needed: the variable's name says it, and no migration
  is added.
- **Let a task or the registry add allowed hosts.** Rejected: a host list from outside the code could
  name this machine (ADR 0014).
- **Run the installed CLI on the host, outside a container.** Never: the agent under evaluation would
  then run on the machine it is evaluated on.
