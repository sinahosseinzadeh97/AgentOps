# ADR 0018: The version of an agent's tool is pinned in its configuration and recorded on every attempt

Date: 2026-12-06. Status: accepted.

## Context

Harbor installs a real agent's tool inside each trial. Given no version it installs the newest release
of that day (`@openai/codex@latest`, Claude Code's `latest`). Two trials of one registered agent could
therefore differ in the tool itself, and nothing here recorded which release ran: the first real trial
ran Codex CLI 0.174.0, and that number was only in Harbor's own result file.

Harbor accepts a version for every agent it installs, as the agent argument `version`, and writes a
version into the trial's `result.json` (`agent_info.version`). Which version that is depends on the pin
(read in `harbor/agents/installed/base.py`): with none, Harbor runs the tool's own `--version` after
the install and records the answer; with a pin, it installs exactly that release and records the pin,
without asking the tool.

## Decision

1. **A pinned version is part of the agent's configuration.** `register_agent(version=...)` stores it
   as `kwargs.version`. No new column: the arguments are already part of the configuration's hash and
   already never change. Two versions of one tool are two configurations with two hashes, so runs of
   them are not taken for the same agent.
2. **It goes to Harbor on every launch**, as `--ak version=<v>`, like every other argument.
3. **A version is three numbers with an optional suffix** (`0.174.0`, `2.1.5-beta.1`), checked in the
   service and in the API by one pattern. Never a word such as `latest`, and no leading zeros. Two
   reasons beyond tidiness: Harbor writes the version into a shell command it runs in the container,
   and Harbor reads an argument such as `1.10` as the number 1.1.
4. **An agent registered without a version has none, and says so.** The API returns `version: null`,
   the registry page flags a real agent as "not pinned", the command line prints "version not pinned".
   Nothing fills in "latest": the worker passes no version, and Harbor installs whatever is newest.
5. **Every attempt records the version Harbor reported** (`attempt.agent_version`, a new column),
   read from Harbor's result. Harbor's "unknown", a missing value, a word and anything else that does
   not start with a number are stored as NULL: not recorded. It is recorded for an attempt that failed
   after its install too.
6. **The tool's own word is shown beside it.** A real agent's trajectory names the version the tool
   wrote about itself during the run, and that was already stored with the evidence. The attempt's
   response carries it as `agent_version_logged`, and the page flags an attempt where the two differ.
   For a pinned agent this is the independent reading; Harbor's is the request.
7. **Existing configurations are not changed.** The agent that ran the first trial stays unpinned; a
   pinned one is a new registration.

## Consequences

- Measured on real installs that started no agent and called no model (`spikes/agent_install.sh`,
  2026-12-06): pinned to 0.173.0 while the newest release was 0.174.0, Harbor recorded 0.173.0 and
  the installed tool, asked afterwards in a copy of the container with no network, said
  `codex-cli 0.173.0`. Not pinned, Harbor recorded 0.174.0. Claude Code pinned to 2.1.337: Harbor
  recorded 2.1.337 and the tool said `2.1.337 (Claude Code)`; that was also the newest release, so
  for Claude Code the pin was not shown to select an older one.
- For the first real trial both readings exist and agree: Harbor's result and Codex's own trajectory
  both say 0.174.0. That attempt predates the column, so its `agent_version` is NULL.
- A pin holds the tool, not the model behind it. A provider can change what a model name serves, and
  nothing here sees that.
- A pinned release can be withdrawn by its publisher. The install then fails, before the agent starts.
- Neither reading is proof against the agent. Harbor's is taken before the agent runs; the
  trajectory's is written by the tool the agent drives, and is untrusted data like the rest of it.
- Nothing yet reads the recorded versions of a run. A comparison report names each run's
  configuration hash, so two pinned versions show as two configurations. An unpinned run whose
  attempts drifted across a release keeps one hash, and the drift is visible only attempt by attempt.
  Flagging such a run is the next step when unpinned runs matter.
- The reference and simulated agents report their own fixed versions (`1.0.0`, `1`), which are
  recorded the same way and mean nothing more than that.

## Alternatives

- **A `version` column on `agent_config`.** Not needed: `kwargs` already carries it into the hash and
  onto Harbor's command line, and a column would have to be kept in step with both.
- **Require a version.** Rejected for now: the owner's first agent is unpinned and must stay readable,
  and a required field would be filled with whatever is newest, which is the same drift with a number
  on it. It is shown instead.
- **Resolve "latest" to a number at registration.** Rejected: registering runs nothing and reaches no
  network, and it should stay that way.
- **Pin by an image digest with the agent already installed.** Stronger, and the same step ADR 0017
  names for the network. Not built.
