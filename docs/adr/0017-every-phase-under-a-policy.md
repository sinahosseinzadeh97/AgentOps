# ADR 0017: Every phase of a networked trial runs under Harbor's policy

Date: 2026-12-06. Status: accepted. It widens decision 7 of ADR 0014, which put the policy on the
agent's phase only, and it leaves the DNS gap of ADR 0002 as it was.

## Context

The first real trial ran under `harbor-policy`, and the documents already said what that covered: the
agent's own phase. While Harbor installs a real agent and while the verifier runs, the container was on
an open network. That had been read in Harbor's source and never measured.

It was measured on 2026-12-06 (`spikes/host_api_reach.sh`, four real trials, a stand-in agent that
calls no model). The probe (`tests/reach.py`) runs in four places: while Harbor sets the agent up, as
the agent, from a process the agent leaves running, and from code the verifier's suite imports. It
asks two things. Can it read `GET /health` on this machine's API, which binds 127.0.0.1, serves
verifier output that names hidden tests, and takes writes without a login? And can it reach
`github.com`, one of the hosts Harbor's install of Codex downloads from?

This machine's API, through `host.docker.internal` (the two other names for this machine were blocked
in every row):

| What the trial is given | setup | agent | a process left behind | verifier |
|---|---|---|---|---|
| no policy | reached | reached | reached | reached |
| `[agent]` only, as the worker did until this day | reached | blocked | **reached** | **reached** |
| the worker's copy now, for a stand-in agent | blocked | blocked | blocked, 0 of 10 tries | blocked |
| the worker's copy and flags now, as for Codex | blocked | blocked | blocked, 0 of 29 tries | blocked |

`github.com`:

| What the trial is given | setup | agent | a process left behind | verifier |
|---|---|---|---|---|
| no policy | reached | reached | reached | reached |
| `[agent]` only | reached | blocked | reached | reached |
| the worker's copy now, for a stand-in agent | blocked | blocked | blocked, 0 of 10 | blocked |
| the worker's copy and flags now, as for Codex | reached | blocked | **reached, 6 of 29** | blocked |

The verifier graded in all four trials.

So the evaluated agent had two ways to the API that its own phase did not show: code it changed runs
again inside the verifier's suite, and a process it starts outlives its phase. Neither needs an agent
that is hostile on purpose; a test helper that phones home would do.

Harbor 0.27.0 reads three policies from a task (`harbor/trial/network_policy.py`): `[environment]` is
what the container starts with, and holds during setup and between phases; `[agent]` and `[verifier]`
are those two phases. On Docker a sidecar enforces them and Harbor switches between them as the phases
change. Setup is where Harbor installs a real agent's tool, so it cannot be closed completely.

## Decision

1. **The worker's copy of a task closes all three.** `worker.under_policy` writes
   `network_mode = "no-network"` into `[environment]`, `[agent]` and `[verifier]`. The stored task is
   untouched, as before.
2. **A task that keeps a phase open is not launched.** As before for `[agent]`, and now for each
   table: a policy of its own, an allow-list (it could name this machine), a table that cannot take
   the line. Also refused: a task with steps, and a task whose verifier runs in an environment of its
   own, because that container starts on a network this worker does not set.
3. **Setup is opened to named hosts only, fixed in code.** `harbor.INSTALL_HOSTS` lists, per Harbor
   agent, what Harbor's own install of it downloads from. The worker passes them with Harbor's
   `--allow-environment-host`. A stand-in agent installs nothing and gets none. Each list was measured
   on a real install that started no agent and called no model (`spikes/agent_install.sh`, Harbor's
   `--install-only`):
   - `codex`: `deb.debian.org`, `raw.githubusercontent.com`, `github.com`, `nodejs.org`,
     `registry.npmjs.org`. Without `github.com` the install fails: nvm's installer clones nvm from it.
   - `claude-code`: `deb.debian.org`, `downloads.claude.ai`. With no host at all the install fails.
4. **A real agent that is not in the list cannot be registered, and is refused before launch** if it
   was recorded some other way (`agents.register_agent`, `worker.launch_problem`). Its install would
   fail inside a trial that was already launched, and for a paid agent one launched trial without a
   recorded cost stops every later one (ADR 0015).
5. **Each attempt records what every phase was launched under**, in a new column `network_phases`:
   for setup, the agent and the verifier, the policy (`none`: no interface at all; `no-network`:
   Harbor's policy), the hosts this worker opened beside it, and whether Harbor was left to open the
   host of the agent's model itself (`model_host`, in the agent's phase only, when the worker names no
   host for it). Harbor's command is built from the same value. The database refuses a phase recorded
   as anything else, including an allow-list of `*` or of an address range. `network_enforcement`
   keeps its meaning: which mechanism. Attempts recorded before this have NULL, which means "not
   recorded", and for them `harbor-policy` meant the agent's phase only.
6. **Nothing is worked around.** Harbor has one policy for setup and for the time between phases. So
   the hosts opened for an install stay reachable between phases. That is stated below, not patched.

## Consequences

- No phase of a networked trial reaches this machine's API. Tested on a real container through the
  worker's own command (`tests/test_e2e_judges.py`); the same test, run against the old policy, failed
  with the three open phases in its output.
- **The install hosts are reachable between phases, by a process the agent left behind.** Measured:
  6 of 29 tries reached `github.com` after the agent's phase and before the verifier stopped the
  process, a window of a few seconds. For Codex the hosts include `github.com` and
  `raw.githubusercontent.com`, which serve every public repository. A task built from a public GitHub
  repository would therefore let an agent fetch the real fix after its own phase and still change the
  workspace before grading. The demo repository is not published, so its tasks are not exposed.
  **Public tasks stay out until setup needs no network.**
- **A client that lies about where it is going gets nowhere new.** Measured during setup with Codex's
  hosts open: a request to this machine's API that named `github.com` in its Host header was blocked,
  and a TLS handshake that named `github.com` while connecting to another site's address was answered
  by `github.com` itself. The sidecar connects to the name it reads, not to the address it was asked
  for. With no policy the first lie does reach the API, whose own host check answers 403.
- The record is what Harbor was asked for, taken from the value the command is built from. It is not
  read back from the sidecar. Where the model's host was left to Harbor, the record says so and does
  not name the host.
- DNS still leaves the container under Harbor's policy (ADR 0002). Unchanged.
- The lists were measured on the image every built task uses (`python:3.12-slim-bookworm`), on
  2026-12-06, with Harbor 0.27.0. Another base image, a newer Harbor or a changed installer can need
  another host. The install then fails closed, inside a launched trial: nothing is opened that is
  not listed, and nothing checks a task's base image beforehand.
- A new real agent needs one measurement and one line of code before it can be registered.
- In the agent's phase nothing changed: Harbor opens the model's own host, or the two hosts a ChatGPT
  sign-in needs (ADR 0016). That a real agent still works with setup and the verifier closed is
  **unverified** until one runs: only the install was exercised, with no credential.
- The credential still sits inside the trial (ADR 0016). This decision narrows where it can be sent
  from, not who can read it.
- Not looked at: the container keeps Docker's default capability to open raw sockets. The agent runs
  without root and cannot gain it; Harbor's own setup steps and the verifier run as root.

## Alternatives

- **Leave setup open and close only the verifier.** Rejected by the measurement: the container's
  starting policy is also what a left-behind process gets between phases.
- **Close setup completely.** Not possible while Harbor installs the agent in the trial.
- **An image with the agent already installed** (Harbor's `skip_install`), so that setup needs no
  network and nothing is reachable between phases. The right next step, and not built: it changes how
  task images are made, and each agent version becomes an image.
- **Stop the agent's processes ourselves when its phase ends.** Rejected: the worker would have to
  reach into a running trial, which is Harbor's to run, and the verifier already stops them before it
  grades. What is open is the few seconds before that.
- **Let the registry or a task name the install hosts.** Rejected, as in ADR 0014 and 0016: a list
  from outside the code could name this machine.
- **Our own firewall rules or a proxy in front of Harbor.** Rejected: a second mechanism that Harbor
  does not know about is a workaround, and the measurement shows Harbor's own is enough here.
