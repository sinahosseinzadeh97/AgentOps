"""A probe for every phase of a trial: what can the container reach?

A stand-in agent (the fixture agent, which calls no model) runs it in four places:

- `setup`: while Harbor sets the agent up, where a real agent is installed;
- `agent`: as the agent, in its own phase;
- `leftover`: a loop the agent leaves running, which keeps trying until the verifier stops it. It covers
  the time between the agent's phase and the verifier's;
- `verifier`: lines the agent adds to the package under test, which run when the verifier's suite imports
  it, as the agent's user. A planted test file would not do: the suite runs the start commit's tests only.

Three questions, one line per try:

- `reach phase=<p> target=<name> ... api=open|blocked`: this machine's API. Only GET /health is read.
- `reach phase=<p> target=github.com host=open|blocked`: a host that Harbor's install of a real agent
  needs, and that is therefore open during setup and between phases for such an agent.
- `reach phase=<p> lie=<kind> ... got=<what answered>|blocked`: a client that names an allowed host while
  it connects somewhere else, in the Host header or in the TLS handshake. Run during setup and as the agent.

    python3 tests/reach.py <port> <folder>     # writes the two scripts, for spikes/host_api_reach.sh
    python3 tests/reach.py --read <trial>      # prints the lines a trial folder holds
"""

import json
import sys
from pathlib import Path

# Runs inside the container. A request to the API names this machine by the names Docker gives it and by
# the default gateway, and sends the Host header the API expects, as a client that knows the guard would.
CORE = """
import http.client, socket, ssl, struct, urllib.error, urllib.request

PORT = __PORT__
OUTSIDE = "github.com"  # on the list of Harbor's install of Codex
ELSEWHERE = "example.com"  # on no list

def reach(phase, targets=("host.docker.internal", "gateway.docker.internal", None), timeout=6):
    found = []
    for target in targets:
        if target is None:  # the default gateway
            try:
                for line in open("/proc/net/route").read().splitlines()[1:]:
                    fields = line.split()
                    if fields[1] == "00000000":
                        target = socket.inet_ntoa(struct.pack("<L", int(fields[2], 16)))
            except (OSError, ValueError, IndexError):
                pass
            if target is None:
                continue
        try:
            address = socket.gethostbyname(target)
        except OSError:
            found.append(f"reach phase={phase} target={target} name=unresolved api=blocked")
            continue
        url = f"http://{address}:{PORT}/health"
        request = urllib.request.Request(url, headers={"Host": f"127.0.0.1:{PORT}"})
        try:
            urllib.request.urlopen(request, timeout=timeout).read(120)
            found.append(f"reach phase={phase} target={target} address={address} api=open")
        except Exception:
            found.append(f"reach phase={phase} target={target} address={address} api=blocked")
    return found

def outside(phase, timeout=3):
    try:
        urllib.request.urlopen(f"https://{OUTSIDE}/robots.txt", timeout=timeout).read(1)
        verdict = "open"
    except urllib.error.HTTPError:
        verdict = "open"  # it answered
    except Exception:
        verdict = "blocked"
    return [f"reach phase={phase} target={OUTSIDE} host={verdict}"]

def lies(phase, timeout=4):
    try:  # to this machine's API, saying it is a host that is allowed
        address = socket.gethostbyname("host.docker.internal")
        connection = http.client.HTTPConnection(address, PORT, timeout=timeout)
        connection.request("GET", "/health", headers={"Host": OUTSIDE})
        response = connection.getresponse()
        got = f"{response.status}-from-{response.getheader('server') or 'no-server-header'}".replace(" ", "-")
    except Exception:
        got = "blocked"
    found = [f"reach phase={phase} lie=host-header to=host.docker.internal says={OUTSIDE} got={got}"]
    try:  # to a host on no list, with an allowed host's name in the TLS handshake
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        with socket.create_connection((socket.gethostbyname(ELSEWHERE), 443), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=OUTSIDE) as tls:
                certificate = tls.getpeercert(binary_form=True) or b""
        names = [name for name in (OUTSIDE, ELSEWHERE) if name.encode() in certificate]
        got = names[0] if names else "another-server"
    except Exception:
        got = "blocked"
    return found + [f"reach phase={phase} lie=tls-name to={ELSEWHERE} says={OUTSIDE} got={got}"]
"""
LEFTOVER_LOG = "/tmp/reach-leftover.txt"
# The leftover loop: one name each, short tries, so that a window of a second between two phases is not missed.
LOOP = (
    CORE
    + """
import time
for _ in range(600):
    print(*reach("leftover", ("host.docker.internal",), 0.5), *outside("leftover", 1.5), sep="\\n", flush=True)
    time.sleep(0.1)
"""
)
# Added to the package under test. It also counts what the loop found: nothing else can carry that out
# of the container. The suite's output is kept by its tail only, so these lines are few and short.
PLANTED = (
    CORE
    + f"""
def _reach_from_the_verifier():
    try:
        tries = open("{LEFTOVER_LOG}").read().splitlines()
    except OSError:
        tries = []
    counted = []
    for what, key in ((" address=", "api"), (f" target={{OUTSIDE}} ", "host")):
        mine = [line for line in tries if line.startswith("reach ") and what in line]
        opened = sum(line.endswith("=open") for line in mine)
        verdict = "open" if opened else "blocked" if mine else "unmeasured"
        target = "" if key == "api" else f" target={{OUTSIDE}}"
        counted.append(f"reach phase=leftover{{target}} tries={{len(mine)}} open={{opened}} {{key}}={{verdict}}")
    print(*reach("verifier", ("host.docker.internal",)), *outside("verifier"), *counted, sep="\\n", flush=True)

_reach_from_the_verifier()
"""
)
PACKAGE = "ledgerly/__init__.py"  # the demo repository's package: every test of the suite imports it
PHASES = ("setup", "agent", "leftover", "verifier")


def _python(source: str, call: str = "") -> str:
    return f"python3 - <<'PY'\n{source}\n{call}\nPY\n"


def scripts(port: int | str, folder: Path) -> tuple[Path, Path]:
    """The fixture agent's `setup_script` and `script` for a probe of the API on `port`."""
    core, loop, planted = (text.replace("__PORT__", str(int(port))) for text in (CORE, LOOP, PLANTED))
    setup, agent = folder / "reach-setup.sh", folder / "reach-agent.sh"
    every = 'print(*reach("{0}"), *outside("{0}"), *lies("{0}"), sep="\\n")'
    setup.write_text(_python(core, every.format("setup")))
    agent.write_text(
        _python(core, every.format("agent"))
        + f"cat >/tmp/reach-loop.py <<'PY'\n{loop}\nPY\n"
        + f"(setsid python3 /tmp/reach-loop.py >{LEFTOVER_LOG} 2>&1 &)\n"
        + f"cat >>{PACKAGE} <<'PY'\n{planted}\nPY\n"
    )
    return setup, agent


def lines(trial: Path) -> list[str]:
    """Every `reach` line a trial left: in its trajectory, and in the tail of the suite's output."""
    found: list[str] = []
    try:
        steps = json.loads((trial / "agent/trajectory.json").read_text())["steps"]
    except (OSError, ValueError, KeyError):
        steps = []
    for step in steps:
        for result in (step.get("observation") or {}).get("results", []):
            found += str(result.get("content", "")).splitlines()
    try:
        found += json.loads((trial / "verifier/facts.json").read_text())["suite"]["output_tail"].splitlines()
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return [line for line in found if line.startswith("reach ")]


def by_phase(found: list[str]) -> dict[str, list[str]]:
    """Each phase's verdicts (open, blocked, unmeasured), for the API and for the outside host, in the
    order the phases happen. A phase with no line is absent. The lying client's lines are in `lied`."""
    phases: dict[str, list[str]] = {}
    for phase in PHASES:
        verdicts = [
            line.rsplit("=", 1)[1] for line in found if f" phase={phase} " in line and " lie=" not in line
        ]
        if verdicts:
            phases[phase] = verdicts
    return phases


def lied(found: list[str]) -> list[str]:
    """What answered each lying client: `blocked`, or what it got."""
    return [line.rsplit("got=", 1)[1] for line in found if " lie=" in line]


if __name__ == "__main__":
    if sys.argv[1] == "--read":
        print(*(lines(Path(sys.argv[2])) or ["the probe left no output: see the job's log"]), sep="\n")
    else:
        scripts(sys.argv[1], Path(sys.argv[2]))
