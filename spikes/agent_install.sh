#!/usr/bin/env bash
# S9: does Harbor's own install of a real agent work behind the hosts the worker opens for setup, and
# does a pinned version install? `--install-only`: Harbor builds the task's container, installs the
# agent's CLI in it and stops. The agent is never started, no model is called and no credential is
# passed: this costs nothing and uses no subscription. The task's copy and the opened hosts come from
# the worker's own code (worker.under_policy, harbor.network_phases), so setup here is setup in a trial.
#   bash spikes/agent_install.sh codex 0.174.0                 # pinned
#   bash spikes/agent_install.sh codex                         # not pinned: whatever is newest today
#   EXTRA_HOSTS="a.example b.example" bash spikes/agent_install.sh <agent>   # try hosts not yet listed
#   MODEL=anthropic/claude-sonnet-4-5 bash spikes/agent_install.sh claude-code   # Harbor wants a model
#                                                              # named for the agent; it is never called
# Prints the version Harbor recorded and, separately, what the installed tool says about itself: for a
# pinned agent Harbor records the version it was asked for, without asking the tool. Or how the install
# failed. Exit status 0: this measures.
set -uo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
agent="${1:?usage: agent_install.sh <harbor agent> [version]}"
version="${2:-}"
task_id="ledgerly--tax-rounding-half-up"
work="$root/.work/spikes/s9-$(date +%Y%m%d-%H%M%S)"
jobs="$work/jobs"
mkdir -p "$jobs" "$work/cwd" "$work/task"
cp -R "$root/demo/tasks/$task_id" "$work/task/$task_id"

hosts=$(cd "$root" && uv run python - "$work/task/$task_id/task.toml" "$agent" <<'PY'
import sys
from pathlib import Path

from agenteval.harbor import TrialSpec, network_phases
from agenteval.worker import under_policy

config = Path(sys.argv[1])
config.write_text(under_policy(config.read_text()))
print(*network_phases(TrialSpec(config.parent, "s9", sys.argv[2], None, {}, True))["setup"]["hosts"])
PY
) || { echo "could not prepare the task's copy"; exit 0; }
echo "== S9 $agent ${version:-not pinned}: setup under no-network, opened to: ${hosts:-nothing} ${EXTRA_HOSTS:-}"

args=()
set -f # a host is a word, never a pattern
for host in $hosts ${EXTRA_HOSTS:-}; do args+=(--allow-environment-host "$host"); done
set +f
[ -n "$version" ] && args+=(--ak "version=$version")
# keep_containers: the container is stopped, not removed, so that the installed tool can be asked below.
(cd "$work/cwd" && /usr/bin/env -i "PATH=$PATH" "HOME=$HOME" HARBOR_TELEMETRY=0 "PYTHONPATH=$root" \
  "$root/.tools/harbor/bin/harbor" run -e docker -o "$jobs" -k 1 -n 1 --yes --quiet --install-only \
  -p "$work/task/$task_id" --job-name s9 -a "$agent" -m "${MODEL:-openai/gpt-5}" \
  ${args[@]+"${args[@]}"} --ek keep_containers=true \
  --extra-docker-compose "$root/harbor_ext/hardening.compose.yaml") >"$jobs/s9.log" 2>&1
echo "      harbor exit status: $?"

python3 - "$jobs/s9" <<'PY'
import glob, json, sys
results = glob.glob(sys.argv[1] + "/*/result.json")
if not results:
    print("      no result was written: see the job's log")
for path in results:
    data = json.load(open(path))
    info, problem = data.get("agent_info") or {}, data.get("exception_info") or {}
    print(f"      Harbor recorded: {info.get('name')} version {info.get('version')}")
    if problem:
        print(f"      failed: {problem.get('exception_type')}: {str(problem.get('exception_message'))[-600:]}")
PY

# This run's own trial, by its compose project: the Docker daemon is shared, also with this project's tests.
for trial in "$jobs"/s9/*/; do
  [ -d "$trial" ] || continue
  project="$(basename "$trial" | tr '[:upper:]' '[:lower:]')__env" # Harbor's compose project for a trial
  label="label=com.docker.compose.project=$project"
  main="$(docker ps -aq --filter "$label" --filter label=com.docker.compose.service=main | head -n 1)"
  if [ -n "$main" ]; then
    # Ask the tool itself, in a copy of the stopped container with no network.
    check="s9-check-$project"
    if docker commit "$main" "$check" >/dev/null 2>&1; then
      says="$(docker run --rm --network none --user coder --entrypoint bash "$check" -lc \
        'if [ -s ~/.nvm/nvm.sh ]; then . ~/.nvm/nvm.sh; fi; export PATH="$HOME/.local/bin:$PATH"
         codex --version 2>/dev/null || claude --version 2>/dev/null' 2>/dev/null | tail -n 1)"
      echo "      the installed tool says: ${says:-nothing (it is not installed)}"
      docker rmi "$check" >/dev/null 2>&1
    fi
  fi
  docker ps -aq --filter "$label" | while read -r id; do docker rm -f "$id" >/dev/null 2>&1; done
  docker network ls -q --filter "$label" | while read -r id; do docker network rm "$id" >/dev/null 2>&1; done
  docker rmi "${project}-main:latest" >/dev/null 2>&1
done
echo "== cleaned up this run's own containers, network and image"
echo "Logs and the trial directory: $work"
