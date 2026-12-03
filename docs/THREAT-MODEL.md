# Threat model

Version 2, after M2. Scope: a single-user, local-first tool on the developer's
own machine. It is not a hosted or multi-tenant service.

## What is protected

- The host: files, credentials, SSH keys, the Docker daemon.
- Evaluation integrity: hidden tests, reference fixes, scores, frozen datasets,
  and the validation evidence a dataset was frozen on.
- Provider credentials and spend.
- Private repository content.

## Trust zones

| Zone | Trust | Notes |
|---|---|---|
| Control plane (API, database, UI) | Trusted | Never runs repository or agent code. Reads imported repositories through git plumbing only. |
| Imported repository (a bare mirror in `.data/repos/`) | **Untrusted data** | Its files, hooks and git configuration are never executed or obeyed. |
| Worker (host process) | Trusted | The only component that talks to Docker; runs Harbor and the upstream checkers. |
| Verifier (root, in the trial container, after the agent) | Trusted code in hostile surroundings | Restores protected files; runs workspace code only as the agent's user with a cleared environment. |
| Trial container during the agent phase | Untrusted | The agent and the repository's code. |
| Model providers | External | Receive prompts and whatever the agent sends. |

## Adversaries

1. **The evaluated agent**, which is rewarded for a passing score, not for an honest fix.
2. **Repository content**: instructions planted in files, hostile build or test scripts.
3. **Task-author mistakes**: a leaked fix, or tests that pass without it.
4. **A repository address that is not an address**: git accepts strings that name a
   command to run or that read as an option.

Out of scope: a hostile local user, and kernel or VM escape exploits.

## Threats and controls

| Threat | Control | Status |
|---|---|---|
| Agent reads the fix from git history | Three independent checks: the builder refuses a bundle whose pack holds the fix commit; upstream `check_task.py` inspects the bundle; the Dockerfile's leak guard fails the image build | Tested (a bundle carrying the fix on a second branch fails a real image build) |
| Agent reads a hidden test from git history | The builder refuses a hidden test whose content is already in the start commit's history; the Dockerfile guard checks the same object | Tested |
| The instruction gives the answer away | The builder refuses an instruction that names the fix commit; a benchmark test refuses hidden-test names and lines of the reference patch | Tested |
| Agent reads the controls or the reference patch | `controls/` and `solution/` are never part of the image; `tests/` arrives after the agent has finished | By construction (Harbor's task layout); the image's build context is `environment/` only, which a test checks holds two files |
| Agent works out the completion token | Derived from the hidden tests and the reference patch, which the agent never receives (ADR 0006) | Tested |
| A regression task's working version is in history | Intended: that is how a regression is investigated. It is the older version, not the fix commit | Stated |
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
| Importing a repository runs its code | A bare mirror with no hooks and no working tree; the host's and the repository's git configuration are switched off; profiling uses `ls-tree`, `cat-file` and `log` only | Tested (a repository whose hooks, filters, pager, fsmonitor and build files all leave a marker when run: no marker) |
| Importing changes the original repository | Clone with no hard links into a staging folder; the original is only read | Tested (digest of the original before and after) |
| A repository "address" runs a command or passes as an option (`ext::sh -c ...`, `--upload-pack=...`) | Only a local git folder or `https://github.com/<owner>/<name>` is accepted, before git sees the string; the address follows `--`; transports are limited to `file` and `https` | Tested |
| A task spec reaches outside the repository (`../`, absolute paths, `.git/`) | Spec paths are validated; unknown keys and checks are refused | Tested |
| Building a task changes or runs the source repository | All git work happens in a scratch repository that borrows the source's objects | Tested (digest of the source before and after) |
| A task changes after it was validated | Verdicts are tied to the content digest; a changed task has none | Tested |
| A dataset is frozen without validation, even through plain SQL | Database trigger on the draft to frozen change | Tested |
| Validation evidence is edited or deleted | Append-only table (database trigger); the newest verdict wins | Tested |
| Cleanup removes another project's containers or images | The validation adapter removes only this task's exact image tag and containers started from it. Another project runs the same upstream script on this daemon | Tested |
| A page open in the same browser drives the API (a POST needs no permission to be sent; a foreign name that resolves to 127.0.0.1 makes a page same-origin) | The API answers only under this machine's own host names and refuses a write whose `Origin` is not the web app's. CORS alone only hides the response | Tested. There is still no login: anything on this machine that is not a browser can call the API, which is the stated scope of a single-user local tool |
| A hidden test's file name is read by the verifier's shell, which runs as root | The name may hold only letters, digits, `_` and `-`, and is quoted as well; checked when the spec is loaded and again by the builder | Tested (found by the independent security review) |
| Two hidden tests share a file name, so one silently replaces the other | Refused when the spec is loaded and again by the builder | Tested (found by the independent review) |
| A benchmark's `build.sh` runs on the host when a task is built | It is the benchmark's own script, trusted like the specs beside it, and runs under a timeout. A benchmark from someone else must be read like any other code first | Stated: trusted code, not a sandbox |
| An imported repository borrows objects from another folder, so the mirror would depend on files outside the store | The mirror is repacked into a copy that stands alone | Tested |
| A repository's `refs/replace/*` make a commit id show different content | Replacement objects are switched off for import, profiling and building | Tested |
| A commit message forges a record in the history the profiler reads | A record whose commit id is not 40 hex digits is dropped | Tested |
| A huge or hostile repository makes profiling arbitrarily slow | At most 500 files of at most 1 MiB are opened | Tested for the cap. The clone has a 15-minute limit and no size limit |
| A "command" documented in a README is shell text that someone later copies into a spec | Lines with chaining, substitution or redirection are not reported as commands | Tested |
| Validation is interrupted and leaves the checker building images | The checker's process group is stopped before cleanup runs | Tested |
| A verdict is recorded for content that changed while the checker ran, or for a run that skipped controls | Both checkers compare the digest before and after; a controls record must name every declared control | Tested |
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
- Only public GitHub repositories can be imported by address: credential helpers are
  switched off together with the rest of the host's git configuration.
- The profile and the fix-commit candidates are heuristics read from files and commit
  messages. They suggest; a person decides what becomes a task.

## What a hosted deployment would need (not built)

A microVM or gVisor per trial, a separate verifier sandbox, a per-tenant egress
proxy that also controls DNS, secrets in a key-management service, signed task
artefacts, and per-tenant quotas.
