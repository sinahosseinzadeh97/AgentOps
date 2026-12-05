# Threat model

Version 4, after M5. Scope: a single-user, local-first tool on the developer's
own machine. It is not a hosted or multi-tenant service.

## What is protected

- The host: files, credentials, SSH keys, the Docker daemon.
- Evaluation integrity: hidden tests, reference fixes, scores, frozen datasets,
  and the validation evidence a dataset was frozen on.
- Provider credentials and spend, including a credential an agent prints into its own evidence.
- Private repository content.
- The evidence behind a score: once stored it is redacted, hashed, and served only as stored.
- The held-out tasks as an estimate: a result on them is worth something only while nothing about
  the candidate was chosen knowing it. Every look is therefore recorded.
- A session's limits: how many candidates it may try, how many trials it may queue, what it may spend.

## Trust zones

| Zone | Trust | Notes |
|---|---|---|
| Control plane (API, database, UI) | Trusted | Never runs repository or agent code. Reads imported repositories through git plumbing only. |
| Imported repository (a bare mirror in `.data/repos/`) | **Untrusted data** | Its files, hooks and git configuration are never executed or obeyed. |
| Worker (host process) | Trusted | The only component that talks to Docker; runs Harbor and the upstream checkers. |
| Verifier (root, in the trial container, after the agent) | Trusted code in hostile surroundings | Restores protected files; runs workspace code only as the agent's user with a cleared environment. |
| Trial container during the agent phase | Untrusted | The agent and the repository's code. |
| Trial folder on the host (`.data/jobs/`) | **Untrusted data** | Whatever the trial left, copied out by Harbor as it is. Read once by the worker, never served. |
| Artifact store (`.data/artifacts/`) | Trusted, redacted | The only evidence the API serves, each file under a recorded hash. |
| Instruction bundle (`instruction_bundle`) | **Untrusted data** | Text a person supplies, and later perhaps a model. Stored and shown as text; handed to an agent inside a trial; never parsed or run on the host. |
| Model providers | External | Receive prompts and whatever the agent sends. |

## Adversaries

1. **The evaluated agent**, which is rewarded for a passing score, not for an honest fix.
2. **Repository content**: instructions planted in files, hostile build or test scripts.
3. **Task-author mistakes**: a leaked fix, or tests that pass without it.
4. **A repository address that is not an address**: git accepts strings that name a
   command to run or that read as an option.
5. **What a trial leaves behind**: the agent decides what its trajectory says, what its
   diff contains and what sits in its log folder, and all of it is read on the host.

6. **An instruction file**: text that will be handed to an agent. It can be built to be slow to
   read, to name a path or a command where a name is expected, or to look like markup.
7. **The loop's own operator in a hurry**: looking at held-out results until one is good, raising a
   budget, accepting a higher average that hides a regression. Mistakes more than attacks, and the
   ones an optimization loop makes easy.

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
| Runaway spend in a loop | Every queueing is checked against the session's iteration limit, attempt budget and cost budget, under a lock on the session; the limits cannot be changed afterwards; a session for an agent that can reach a model must have a cost budget (service and database); no paid call without approval | Tested for the mechanism, with costs written by tests and with a simulated agent on real containers. No agent that spends money has run. The cost budget stops between experiments, not within one (ADR 0012) |
| A trial ends without a recorded cost, or was tried twice and kept only its last try's cost, and a cost budget counts the rest as free | A cost that was not recorded is unavailable: under a cost budget one such trial stops further queueing (`cost_unverifiable`) | Tested, also on real containers. Found in part by the independent review: a retried trial was counted as recorded |
| An agent reports a negative cost to make room in a budget, or one too large to store so that recording its trial fails | Neither is recorded as a cost | Tested (the second found by the independent review) |
| An agent that calls a model is labelled simulated and so gets a session without a cost budget, or is relabelled afterwards | A cost budget is required for any agent of kind `real`, with a model or with a network; an agent configuration never changes once recorded | Tested through plain SQL (found by the independent review) |
| A budget is raised in the middle of a session, or the ledger is edited | The session's limits are fixed by a trigger; the ledger, the champion history and the held-out record refuse UPDATE and DELETE | Tested through plain SQL. Emptying a whole table is not seen by a row trigger: see "What is not claimed" |
| Trials are spent on a candidate nobody approved | A candidate is evaluated only after a person approved it; the database refuses an experiment for a candidate without an approver | Tested |
| A candidate that solves more tasks and edits a test, leaves its scope or breaks an architecture rule becomes champion | The gate rejects any regression of a critical check on any development task, whatever the aggregate (ADR 0012) | Tested, and on real containers (`tests-untouched`) |
| A result that was not recorded hides a regression, or counts against a candidate | Neither: the verdict is inconclusive and the champion stays. A policy that should have been applied and has no result counts as not recorded | Tested (the second half found by the independent review) |
| The caller picks the seed of the gate's test until a borderline candidate passes | The gate takes no parameter; its seed is fixed and recorded | Tested (found by the independent review) |
| A candidate is tuned on the held-out tasks: it is run on them before it is accepted, or again and again | Held-out tasks run once, for a candidate the gate accepted: the service refuses anything else, and the database refuses a run with a bundle outside the development split unless it comes with the record of such an evaluation. Each evaluation is numbered, within its session and across all sessions on the dataset version, and a later one says what it is worth | Tested through the service, the API and plain SQL. Not secrecy: see "What is not claimed" |
| The held-out tasks are listed as development tasks in a new dataset version, and tuned on there | A run with a bundle is refused on a development task that another frozen dataset version holds out | Tested (found by the independent review) |
| The experiments endpoint is used to run a candidate's file on held-out tasks | It takes neither a bundle nor a split, and names beginning with `opt.` are reserved | Tested |
| An accepted candidate loses its one held-out evaluation because another candidate's trials are running | One candidate is evaluated at a time: none is queued while another awaits the gate | Tested (found by the independent review) |
| An instruction file is built to make whatever reads it slow | At most 64 KiB (API, service and a database CHECK); the host only encodes and hashes it; the simulated agent's reader is one pass with no pattern | Tested on inputs twice as large, and on the shapes built to be slow |
| An instruction file is executed or interpreted on the host | It is stored as text and written to a file as bytes; the one program that reads its directives runs inside the trial container | Tested (the text comes back byte for byte; a file that would leave a marker if expanded leaves none) |
| A directive names a path or a command where a control's name is expected (`../../etc/passwd`, `alt-fix; id`) | A name is letters, digits, dot, dash and underscore, at most 100 characters, and is looked up as `<name>.patch` in one folder; `git apply` gets an argument vector | Tested |
| An instruction file shown in the page runs as markup | Rendered as text in a `pre` | By construction; checked in a browser, not by an automated test |
| An instruction file carries text aimed at a model that proposes the next candidate | No model-backed proposer exists: the interface is registered as unverified and unavailable | Not built |
| An instruction file, with repository content, is sent to a provider by a real agent | Needs consent to the data flow before the first real run | Planned (M6) |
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
| An agent prints a credential, and it is stored or served with the evidence | Every artifact is redacted before it is written; derived records are computed from the redacted copy or redacted before storage; the API reads only the artifact store (ADR 0007) | Tested: planted secrets of ten kinds never reach the database, the store or a response, without containers and on a real trial |
| A credential the worker holds is echoed without its name | The values of credential-named variables in the worker's environment are removed wherever they appear | Tested |
| A credential travels in a file name instead of file content | Paths in change lists, labels and violations are redacted too | Tested |
| A credential travels in an exception's text | A failed try's error text is redacted before it is stored | Tested |
| Stored verifier output hands a later attempt the completion token | The task's tokens are removed from everything stored; the marker line never keeps a token | Tested |
| Stored verifier output hands a later attempt the hidden tests' names and failures | Not removed: it is the evidence a person needs. It is reachable only through the API | Open for real agents: whether a trial under Harbor's network policy can reach the host's API is not tested. Agents with no network cannot (S1e) |
| A link in the trial's log folder makes the worker copy a host file into the store | A link is refused, also when a folder above the file is the link; files are opened without following links | Tested |
| A huge, deeply nested or malformed trajectory exhausts or crashes the worker | Size limits before reading (10 MiB, 5 MiB), a depth limit of 64, compact storage, a parser that fails closed, a reader that never raises on a malformed step | Tested. A 10 MiB file of empty objects, the worst case, still peaked at about 500 MB of memory for 4 seconds when measured here: stated |
| A line of output is built to make a redaction pattern backtrack, so a worker slot hangs, and hangs again after every restart | Every pattern runs in one pass; no two unbounded repeats cover the same characters | Tested with the input built for each pattern (found by the independent review: 60 kB once took 12 seconds, growing with the square) |
| One NUL or half a surrogate pair, anywhere an agent can write, makes all of an attempt's evidence unstorable | Replaced during redaction; artifacts, labels and policy results are stored in savepoints of their own | Tested (found by the independent review) |
| An agent writes `[REDACTED:` in front of a secret so that it is taken for one already removed | Only one of our own markers, followed by nothing but punctuation, is left alone | Tested (found by the independent review) |
| Evidence is swapped on disk after it was stored | A stored file is served only if its size and SHA-256 match the recorded row | Tested, including a link back to the raw file |
| Evidence shown in the page runs as markup | The page renders evidence as text only | By construction; checked by reading the web source, not by an automated test |
| Applying policies to an agent's diff runs its code, follows its links or writes outside a scratch folder | The diff is applied to a private index in a scratch repository with no working tree, hooks or configuration; source is parsed with `ast`, never imported (ADR 0009) | Tested (a path outside the repository is refused; a link is listed and not read; source that would leave a marker if run leaves none) |
| An agent hides a violation from the policy rules | A computed import is reported as unreadable, an unparsable file is listed as skipped | Tested for those two. A name built at run time, `getattr` or `exec` is not seen: stated limit |
| A newline in a file name, a form feed or vertical tab in a comment, or a link named like a module makes a rule look the other way | Paths are matched whole; lines are counted as Python counts them; a link or submodule is listed as unread; a Python shebang is read as Python | Tested (all three found by the independent review) |
| A binary patch in the diff makes git inflate gigabytes | A diff carrying a binary patch is refused before git sees it; the verifier writes text diffs | Tested |
| A file of repeated lines makes the line comparison take minutes | A changed file longer than 20,000 lines is listed as skipped | Tested for the limit |
| A policy result that could not be computed reads as "no violations" | `unavailable` with the reason, never an empty list of violations | Tested |
| The lifecycle file is used to inject events | It is written by our plugin inside Harbor's process on the host, in a folder no container mounts; every line is validated against a fixed set of events; relaying never raises | Tested for malformed and unknown lines |
| An open event stream keeps polling after its page is closed | The stream ends when the connection does | Tested against a real server |
| A task joins a dataset version while it is being frozen, so it is neither validated nor hashed | The membership trigger holds the version; a freeze waits for it or the insert is refused | Tested (the race was reproduced first) |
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
- Redaction finds what is shaped like a secret or known to the worker to be one. A secret
  that is encoded, split, or ordinary-looking and unknown is not found, and a lower-case
  `password=...` in free text is left alone.
- The raw trial folder stays on this machine's disk, unredacted, under `.data/jobs/`. It is
  not served, and nothing removes it.
- The Architecture Guardian is a linter over what an attempt changed. It does not stop
  anything from running and does not change a score.
- A failure label says which rule fired on recorded evidence. It is not a diagnosis.
- The seal on the held-out tasks is not secrecy. The tasks are files in this repository, an ordinary
  experiment without a bundle may run them, and a person can read both. The seal covers the loop's own
  records: it makes a look deliberate, counted and visible. The held-out experiment's own page shows
  each attempt as it ends; only the session view waits for all of them.
- The database cannot know that the gate ran. It checks that a candidate's state and its recorded
  verdict agree and that a held-out evaluation belongs to an accepted candidate. A person who writes
  every one of those rows by hand gets through, and emptying a whole table is not seen by a row
  trigger. That person is the local user with database access, who is out of scope; the triggers
  catch a mistake in the service.
- The gate tests each candidate at 5%. It does not correct across the candidates of a session, so a
  long session will accept a candidate that is no better more often than 5% of the time.
- Reading a session enters ended experiments in its ledger. That is a write behind a GET, which the
  origin guard does not cover; it is idempotent and writes only what the next action would.

## What a hosted deployment would need (not built)

A microVM or gVisor per trial, a separate verifier sandbox, a per-tenant egress
proxy that also controls DNS, secrets in a key-management service, signed task
artefacts, and per-tenant quotas.
