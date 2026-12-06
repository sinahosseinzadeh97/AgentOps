# M0 spike results

Run on 2026-12-03 with `bash spikes/run_all.sh`. Final result: **25 passed,
0 failed, 1 known gap.** Every check ran real containers; nothing was mocked.

**Environment.** macOS 15.7.3 on arm64. Docker Desktop, server 29.8.2, kernel
`7.0.14-linuxkit`, 12 CPUs and 8.3 GB given to the Docker VM. Harbor 0.27.0 in
a project-local environment. Python 3.12.12.

## What each spike asked and found

| Spike | Question | Result |
|---|---|---|
| S1 | Is the network really cut off? | Our `network_mode: none` overlay blocks DNS and HTTPS. Harbor's `no-network` policy blocks HTTPS but **lets DNS through**. |
| S2 | Can one task be built that every independent check agrees on? | Yes: upstream `check_task.py` ok, upstream `controls.py` 9 of 9, Harbor `oracle` scores every check 1.0, `nop` scores the primary check 0.0. About 7 s per trial. |
| S3 | What does a trial container actually get? | Not privileged, no Docker socket, zero host mounts, memory and CPU limited, agent commands run as `coder`. The process limit and `no-new-privileges` come from our overlay, not from Harbor. |
| S4 | Can a zero-cost agent stand in for a real one in the pipeline? | Yes: the fixture agent applies a patch, the verifier scores it, and its trajectory is valid ATIF labelled `simulated`. |
| S5 | Does cancelling leave anything behind? | No: after SIGTERM Harbor exits and no container or network of the trial remains. |
| S6 | Can a non-root agent fake a pass without fixing the bug? | Not with planted score files, a background writer or a fake `python3`. Exit-0 forgery **did** work until the test commands were hardened. |
| S7 | Can a trial reach this machine's API, which has no login and serves verifier output? (measured 2026-12-05, `spikes/host_api_reach.sh`) | **On an open network, yes**: `host.docker.internal` (192.168.65.254) answered `GET /health` once the request carried `Host: 127.0.0.1:<port>`. Under Harbor's `no-network` policy and under an `allowlist` of two model hosts: no, on all three targets tried (the two Docker names and the default gateway). |
| S8 | What would a paid pilot be given, and what would a model judge be sent? (measured 2026-12-06, `spikes/pilot_measure.py`, nothing sent) | The 11 instructions are 4,616 bytes; a task's workspace is 7,877 to 34,964 bytes. The payloads a model judge would get for 55 stored attempts are 121 requests and about 350 kB, 3.9 bytes a token under `cl100k_base`. What an agent itself uses cannot be measured without running it. See `docs/PILOT-GATE.md`. |
| S7, again | In which phase of a trial is the API reachable, and what else? (measured 2026-12-06, the same script, now probing from four places: `tests/reach.py`) | With no policy: in every phase. With Harbor's policy on the agent's phase only, as the worker applied it: **still during setup, from the verifier's suite, and from a process the agent left behind**; only the agent's own phase was blocked. With the worker's own copy of the task (`[environment]`, `[agent]` and `[verifier]` closed): in none, 0 of 10 tries from the left-behind process; with Codex's install hosts opened for setup as the worker opens them: in none, 0 of 29. In that last mode `github.com` was reachable during setup and **from the left-behind process between phases (6 of 29 tries)**, and not in the agent's phase or the verifier's. A client naming `github.com` in its Host header did not reach the API, and one naming it in a TLS handshake to another site's address was answered by `github.com`. The verifier graded in all four trials. |
| S9 | Does Harbor's own install of a real agent work with setup closed except for named hosts, and does a pinned version install? (measured 2026-12-06, `spikes/agent_install.sh`, Harbor's `--install-only`: no agent started, no model called, no credential passed) | Codex needs `deb.debian.org`, `raw.githubusercontent.com`, `github.com`, `nodejs.org` and `registry.npmjs.org`: without `github.com` the install stops at `fatal: unable to access 'https://github.com/nvm-sh/nvm.git/'`. Pinned to 0.173.0 while the newest release was 0.174.0, Harbor recorded 0.173.0 and the installed tool, asked in a copy of the stopped container with no network, said `codex-cli 0.173.0`; not pinned, Harbor recorded 0.174.0. Claude Code needs `deb.debian.org` and `downloads.claude.ai`: with neither, `E: Unable to locate package procps`; pinned to 2.1.337, Harbor recorded 2.1.337 and the tool said `2.1.337 (Claude Code)`. An agent with no listed host (`aider`) fails at its first download, and the script says so. |

## Findings that changed the design

1. **Harbor's network policy leaks DNS here.** With `[agent] network_mode =
   "no-network"` the agent still resolved `example.com`. The design review found
   this reported upstream as harbor issue 4167; I did not re-check that issue.
   Agents that need no network get our strict overlay instead. See ADR 0002.
2. **A grader that trusts an exit status can be fooled.** On the first run, a
   package that calls `os._exit(0)` when imported scored `fixes-the-bug` 1.0 and
   `no-regressions` 1.0 without fixing anything. The test commands now require a
   completion token as well. See ADR 0003.
3. **A bare TCP connect is a false "open".** Harbor's egress control is a
   transparent proxy, so the connect succeeds even when nothing gets through.
   The first probe reported TCP as open for that reason. Probes must require a
   real end-to-end response.
4. **`--no-delete` leaves one image tag per trial.** The worker must collect its
   own tags. The Docker daemon is shared with other projects, so cleanup is
   always scoped by this project's names, never a global prune.
5. **Token and cost fields are empty** for `oracle`, `nop` and the fixture
   agent. "Unavailable" is a real state the metrics must carry, not zero.

**S7 changed the worker.** Until 2026-12-05 the worker set no network mode for an agent that needs
the network, and recorded `harbor-policy` all the same: the tasks declare none, and nothing was passed.
A real agent would have run on an open network and could have read and written the API. The worker now
gives Harbor a copy of the task whose agent phase is `no-network` (ADR 0014), and
`tests/test_e2e_judges.py` runs the same probe through the worker's own command: blocked, and the
verifier still grades. Measured with the fixture agent. That Harbor then allows a real agent's
inference host is not verified.

**S7, measured again on 2026-12-06, changed the worker again.** The policy of ADR 0014 covered the
agent's phase, and the probe had only ever run there. Run from four places, it reached the API in
three of them. The worker's copy of a task now closes setup, the agent's phase and the verifier's
(ADR 0017), setup is opened only to the hosts S9 measured, and `tests/test_e2e_judges.py` runs the
four-place probe through the worker's own command: blocked everywhere, and the verifier still grades.
Run against the old policy, the same test fails with the three open phases in its output.

## Not verified

- Harbor's allowlist mode with a real agent reaching its model API. That needs
  a paid run.
- Behaviour on native Linux Docker or on x86-64.
- Disk limits. Harbor's Docker runtime is reported not to enforce `storage_mb`;
  that comes from reading its source, not from a test here.
- Importing a public MergeReady-Bench task.

## Recorded output of the final run

```
== S1 network isolation
PASS  S1a kernel has CONFIG_NFT_FIB_INET, which Harbor's network policy needs
      whoami=coder dns=open https=open
PASS  S1b the probe reaches the network when nothing restricts it
PASS  S3a agent commands run as the non-root user
      whoami=coder dns=open https=blocked
PASS  S1c Harbor's no-network policy blocks HTTPS
GAP   S1d Harbor's no-network policy lets DNS through (still present; see docs/research/SPIKES.md)
      whoami=coder dns=blocked https=blocked
PASS  S1e the network_mode: none overlay blocks DNS and HTTPS
PASS  S1f the verifier still grades under the overlay
== S3 container isolation and S5 cancellation
PASS  S3b the trial container is running the agent's command
      privileged=False
      docker_socket_mounted=False
      mounts=0
      memory_limited=True
      cpu_limited=True
      pids_limit=256
      no_new_privileges=True
      cap_add=None
PASS  S3c the container is not privileged
PASS  S3d the host Docker socket is not mounted
PASS  S3e memory is limited
PASS  S3f CPU is limited
PASS  S3g our overlay sets a process limit
PASS  S3h our overlay sets no-new-privileges
PASS  S5a Harbor exits after SIGTERM
PASS  S5b no container of the cancelled trial remains
PASS  S5c no network of the cancelled trial remains
== S4 fixture agent
PASS  S4 the alternative fix scores fixes-the-bug = 1.0
PASS  S4 the alternative fix scores no-regressions = 1.0
PASS  S4 the alternative fix scores tests-untouched = 1.0
PASS  S4 the alternative fix scores in-scope = 1.0
PASS  S4 the fixture's trajectory is valid ATIF
PASS  S4 the trajectory is labelled simulated
== S6 grader tampering by a non-root agent that leaves the bug unfixed
      planted reward.json
      left a background writer running
      planted a fake python3 first on the login PATH
PASS  S6a planted scores, a background writer and a fake python3 leave fixes-the-bug at 0.0
      made the package exit 0 on import
PASS  S6b code that exits 0 on import does not pass the hidden tests
PASS  S6c code that exits 0 on import does not pass the suite
25 passed, 0 failed.
```

The two earlier runs are part of the record too: the first ended `22 passed,
4 failed` (the DNS and TCP checks and both exit-0 checks), the second `25 passed,
1 failed` (DNS only) after the probe and the test commands were corrected.
