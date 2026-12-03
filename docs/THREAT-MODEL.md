# Threat model

Version 1, after M1. Scope: a single-user, local-first tool on the developer's
own machine. It is not a hosted or multi-tenant service.

## What is protected

- The host: files, credentials, SSH keys, the Docker daemon.
- Evaluation integrity: hidden tests, reference fixes, scores, frozen datasets.
- Provider credentials and spend.
- Private repository content.

## Trust zones

| Zone | Trust | Notes |
|---|---|---|
| Control plane (API, database, UI) | Trusted | Never runs repository or agent code. |
| Worker (host process) | Trusted | The only component that talks to Docker; runs Harbor and the upstream checkers. |
| Verifier (root, in the trial container, after the agent) | Trusted code in hostile surroundings | Restores protected files; runs workspace code only as the agent's user with a cleared environment. |
| Trial container during the agent phase | Untrusted | The agent and the repository's code. |
| Model providers | External | Receive prompts and whatever the agent sends. |

## Adversaries

1. **The evaluated agent**, which is rewarded for a passing score, not for an honest fix.
2. **Repository content**: instructions planted in files, hostile build or test scripts.
3. **Task-author mistakes**: a leaked fix, or tests that pass without it.

Out of scope: a hostile local user, and kernel or VM escape exploits.

## Threats and controls

| Threat | Control | Status |
|---|---|---|
| Agent reads the fix from git history | Bundle holds the start commit's history only; the Dockerfile's leak guard fails the build; `check_task.py` inspects the bundle | Tested |
| Agent fetches the fix online (agents needing no network) | `network_mode: none` overlay | Tested (S1e) |
| Agent fetches the fix online (real agents) | Harbor policy allowing only the model host | Known gap: DNS resolves (S1d) |
| Agent edits or weakens existing tests | Protected manifest, restore before grading, `tests-untouched` | Tested (control `edits-tests`) |
| Agent plants score files or leaves a background process | `test.sh` stops leftover processes and removes planted files; `verify.py` locks `/logs/verifier` | Tested (S6a) |
| Agent shadows a module the tests import | Workspace last on the import path, `-I -S`; upstream shadow-import control | Tested (control `shadow-imports`) |
| Agent's code ends the test process early with status 0 | Completion token (ADR 0003) | Tested (S6b, S6c); not proof against an attacker who reads the token |
| Escape to the host through Docker | No socket mount, not privileged, zero host mounts | Tested (S3) |
| Task ships a compose file that adds a socket or privilege | Import refuses tasks with their own compose file | Tested |
| Task runs its agent as root, or links to host files | Import refuses root in any spelling (`root`, `0`, `0:0`) and every symlink | Tested |
| Fork bomb, memory exhaustion | Process limit, memory limit, CPU limit | Limits present (S3); exhaustion behaviour not tested |
| Disk exhaustion | None on the Docker runtime | Not controlled |
| Privilege escalation inside the container | Non-root agent, `no-new-privileges` | Flags present (S3) |
| Provider credentials reach a trial | Harbor is launched with a scrubbed environment; credentials are referenced by variable name | Scrubbed environment tested; passing a named credential planned (M6) |
| Runaway spend | Budget ledger with a hard stop; no paid call without approval | Planned (M5) |
| Importing a repository runs its code | Import only reads; execution needs an explicit action | Planned (M2) |
| Prompt injection from repository content into judges | Content passed as data; validated structured output | Planned (M6) |
| Secrets stored in traces | Redaction before storage | Planned (M3) |
| Command injection or path traversal through API input | Argument vectors, never shell strings; a `task:` path cannot leave the task folder; validated request bodies | Tested |
| Dataset changed after freezing | Database triggers; files and hash re-verified when an experiment starts and before each trial launches | Tested |
| Vendored upstream files drift | Recorded hashes and a test | Tested |

## What is not claimed

- A Docker container is not a security boundary against a determined hostile
  workload. On macOS, trials run inside Docker Desktop's Linux VM, which adds a
  layer, but the design does not rely on it.
- The verifier shares a container with whatever the agent left behind. An agent
  running as root could defeat it, which is why a non-root agent user is
  required.
- In-process test grading cannot be made unforgeable.

## What a hosted deployment would need (not built)

A microVM or gVisor per trial, a separate verifier sandbox, a per-tenant egress
proxy that also controls DNS, secrets in a key-management service, signed task
artefacts, and per-tenant quotas.
