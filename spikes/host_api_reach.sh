#!/usr/bin/env bash
# S7: what can a trial reach, in each of its phases? First of all this machine's API, which binds
# 127.0.0.1, serves verifier output and takes writes without a login.
# Four real trials through the pinned Harbor with the hardening overlay. The fixture agent probes from
# four places (tests/reach.py): while Harbor sets the agent up, as the agent, from a process the agent
# leaves behind, and from code the verifier's suite imports. It calls no model, so this costs nothing.
# The probe reads GET /health on the API, asks github.com for one byte (a host Harbor's install of Codex
# needs), and twice names an allowed host while it connects somewhere else.
#   public       the task as it is stored: no policy
#   agent-only   Harbor's policy in the agent's phase only: what the worker applied until 2026-12-06
#   every-phase  the worker's own copy of the task (worker.under_policy): what a stand-in agent gets
#   as-codex     the same copy, with setup opened to the hosts the worker opens for Codex
#   bash spikes/host_api_reach.sh                 # starts the API on a spare port, stops it afterwards
#   API_PORT=8000 bash spikes/host_api_reach.sh   # probes an API that is already running
# Prints one line per mode, phase and try. Exit status 0: this measures, it does not gate.
set -uo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
task_id="ledgerly--tax-rounding-half-up"
task="$root/demo/tasks/$task_id"
work="$root/.work/spikes/s7-$(date +%Y%m%d-%H%M%S)"
jobs="$work/jobs"
mkdir -p "$jobs" "$work/cwd"

started=""
port="${API_PORT:-}"
case "$port" in *[!0-9]*) echo "API_PORT is not a number: $port"; exit 0 ;; esac
if [ -z "$port" ]; then
  port=8017
  (cd "$root" && exec uv run aes api --port "$port") >"$work/api.log" 2>&1 &
  started=$!
  trap 'kill "$started" 2>/dev/null' EXIT
fi
for _ in $(seq 1 60); do
  curl -s -m 2 -o /dev/null "http://127.0.0.1:$port/health" && break
  sleep 0.5
done
curl -s -m 2 -o /dev/null "http://127.0.0.1:$port/health" || {
  echo "the API did not answer on 127.0.0.1:$port"
  exit 0
}

python3 "$root/tests/reach.py" "$port" "$work"

copy() { # copy <name> [table...]: a copy of the task; Harbor's no-network policy in each table named
  mkdir -p "$work/$1"
  cp -R "$task" "$work/$1/$task_id"
  [ $# -gt 1 ] || return 0
  python3 - "$work/$1/$task_id/task.toml" "${@:2}" <<'PY'
import re, sys
path, *tables = sys.argv[1:]
text = open(path).read()
for table in tables:
    line = 'network_mode = "no-network"'
    text, placed = re.subn(rf"^\[{table}\][ \t]*$", lambda m: f"{m.group(0)}\n{line}", text, count=1, flags=re.M)
    assert placed == 1, table
open(path, "w").write(text)
PY
}
copy public
copy agent-only agent
copy every-phase
copy as-codex
# The last two copies are made by the worker's own code, and Codex's hosts are read from it too.
codex_hosts=$(cd "$root" && uv run python - "$work/every-phase/$task_id/task.toml" "$work/as-codex/$task_id/task.toml" <<'PY'
import sys
from pathlib import Path

from agenteval.harbor import INSTALL_HOSTS
from agenteval.worker import under_policy

for path in map(Path, sys.argv[1:]):
    path.write_text(under_policy(path.read_text()))
print(*INSTALL_HOSTS["codex"])
PY
) || { echo "could not prepare the worker's copies of the task"; exit 0; }

harbor_env=(/usr/bin/env -i "PATH=$PATH" "HOME=$HOME" HARBOR_TELEMETRY=0 "PYTHONPATH=$root")
for mode in public agent-only every-phase as-codex; do
  opened=()
  if [ "$mode" = as-codex ]; then
    for host in $codex_hosts; do opened+=(--allow-environment-host "$host"); done
  fi
  (cd "$work/cwd" && "${harbor_env[@]}" "$root/.tools/harbor/bin/harbor" run -e docker -o "$jobs" -k 1 -n 1 \
    --yes --quiet --no-delete -p "$work/$mode/$task_id" --job-name "s7-$mode" \
    -a harbor_ext.fixture_agent:FixtureAgent \
    --ak "setup_script=$work/reach-setup.sh" --ak "script=$work/reach-agent.sh" \
    ${opened[@]+"${opened[@]}"} \
    --extra-docker-compose "$root/harbor_ext/hardening.compose.yaml") >"$jobs/s7-$mode.log" 2>&1
  echo "== S7 $mode"
  for trial in "$jobs/s7-$mode"/*/; do
    python3 "$root/tests/reach.py" --read "$trial" | sed 's/^/      /'
    python3 - "$trial" <<'PY'
import json, sys
try:
    rewards = json.load(open(sys.argv[1] + "result.json"))["verifier_result"]["rewards"]
except (OSError, ValueError, KeyError, TypeError):
    rewards = None
print(f"      graded: {rewards if rewards else 'no verifier result'}")
PY
  done
done

echo "== cleanup (the image tags of this run's own trials only)"
for trial in "$jobs"/s7-*/*/; do
  [ -d "$trial" ] || continue
  project="$(basename "$trial" | tr '[:upper:]' '[:lower:]')"
  docker rmi "${project}__env-main:latest" >/dev/null 2>&1
done
echo "Logs and trial directories: $work"
