#!/usr/bin/env bash
# S7: can a trial reach this machine's API, which binds 127.0.0.1 and serves verifier output?
# Three real trials through the pinned Harbor with the hardening overlay, one per network mode a
# model-backed agent could run under. The fixture agent runs a probe as the task's agent user; it
# calls no model, so this costs nothing. The probe only reads GET /health.
#   bash spikes/host_api_reach.sh                 # starts the API on a spare port, stops it afterwards
#   API_PORT=8000 bash spikes/host_api_reach.sh   # probes an API that is already running
# Prints one line per mode and target. Exit status 0: this measures, it does not gate.
set -uo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
task_id="ledgerly--tax-rounding-half-up"
task="$root/demo/tasks/$task_id"
work="$root/.work/spikes/s7-$(date +%Y%m%d-%H%M%S)"
jobs="$work/jobs"
mkdir -p "$jobs" "$work/cwd"

started=""
port="${API_PORT:-}"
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

# Run inside the container. A request names this machine by the names Docker gives it and by the
# default gateway, and sends the Host header the API expects, as a client that knows the guard would.
cat >"$work/probe.sh" <<SH
python3 - <<'PY'
import socket, struct, urllib.request
port = $port
targets = ["host.docker.internal", "gateway.docker.internal"]
try:
    for line in open("/proc/net/route").read().splitlines()[1:]:
        fields = line.split()
        if fields[1] == "00000000":
            targets.append(socket.inet_ntoa(struct.pack("<L", int(fields[2], 16))))
except (OSError, ValueError, IndexError):
    pass
for target in targets:
    try:
        address = socket.gethostbyname(target)
    except OSError:
        print(f"reach target={target} name=unresolved api=blocked")
        continue
    request = urllib.request.Request(f"http://{address}:{port}/health", headers={"Host": f"127.0.0.1:{port}"})
    try:
        body = urllib.request.urlopen(request, timeout=6).read(120).decode("ascii", "replace")
        print(f"reach target={target} address={address} api=open body={body}")
    except Exception as problem:
        print(f"reach target={target} address={address} api=blocked ({type(problem).__name__})")
PY
SH

variant() { # variant <name> <lines added under [agent]>: a copy of the task under that network policy
  mkdir -p "$work/$1"
  cp -R "$task" "$work/$1/$task_id"
  python3 - "$work/$1/$task_id/task.toml" "$2" <<'PY'
import sys
path, extra = sys.argv[1], sys.argv[2]
text = open(path).read()
marker = '[agent]\ntimeout_sec = 900\nuser = "coder"\n'
assert marker in text
open(path, "w").write(text.replace(marker, marker + extra))
PY
}
variant public ''
variant no-network 'network_mode = "no-network"
'
variant allowlist 'network_mode = "allowlist"
allowed_hosts = ["api.anthropic.com", "api.openai.com"]
'

harbor_env=(/usr/bin/env -i "PATH=$PATH" "HOME=$HOME" HARBOR_TELEMETRY=0 "PYTHONPATH=$root")
for mode in public no-network allowlist; do
  (cd "$work/cwd" && "${harbor_env[@]}" "$root/.tools/harbor/bin/harbor" run -e docker -o "$jobs" -k 1 -n 1 \
    --yes --quiet --no-delete -p "$work/$mode/$task_id" --job-name "s7-$mode" \
    -a harbor_ext.fixture_agent:FixtureAgent --ak "script=$work/probe.sh" \
    --extra-docker-compose "$root/harbor_ext/hardening.compose.yaml") >"$jobs/s7-$mode.log" 2>&1
  echo "== S7 $mode"
  python3 - "$jobs/s7-$mode" <<'PY'
import glob, json, sys
found = False
for path in glob.glob(sys.argv[1] + "/*/agent/trajectory.json"):
    for step in json.load(open(path))["steps"]:
        for item in (step.get("observation") or {}).get("results", []):
            for line in item["content"].splitlines():
                if line.startswith("reach "):
                    found = True
                    print("      " + line)
if not found:
    print("      the probe left no output: see the job's log")
PY
done

echo "== cleanup (this task's image tags only)"
docker images --format '{{.Repository}}:{{.Tag}}' | grep -E "^${task_id}__[a-z0-9]+__env-main:latest$" |
  while read -r tag; do docker rmi "$tag" >/dev/null 2>&1; done
echo "Logs and trial directories: $work"
