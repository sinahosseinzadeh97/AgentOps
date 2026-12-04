# ADR 0007: Evidence is redacted once, at ingest, and served only from the artifact store

Date: 2026-12-03. Status: accepted.

## Context

A score needs the evidence behind it: what the agent did, what it changed, what the verifier
said. That evidence is written inside the trial, by the agent and by code the agent wrote. It
can hold a credential (an agent that prints its environment), and it can be shaped to attack
whoever reads it (a link to a host file, a 2 GB "trajectory"). Harbor copies the container's
log folder to the host as it is, links included.

## Decision

1. **One boundary.** When an attempt ends, the worker copies four files out of Harbor's trial
   folder into `.data/artifacts/<attempt>/t<try>/`: the trajectory, the diff, the verifier's
   facts and the verifier's output. Each is redacted before it is written. Everything derived
   afterwards (trajectory counts, failure labels) is computed from the redacted copy. What is
   derived from the raw diff (policy violations: paths and names) is redacted before storage.
2. **The API reads the artifact store and the database, never the trial folder.** A stored
   file is served only if its size and SHA-256 still match the recorded row; otherwise the
   request is refused with `artifact_changed`.
3. **What counts as a secret** (`redaction.py`), in this order: values this process knows
   (credential-named environment variables, the task's completion tokens), shapes (private
   keys, URL credentials, bearer tokens, provider key formats), upper-case credential
   variables being assigned, and JSON fields named like credentials. Where removing too much
   and removing too little pull apart, it removes too much. Only one of our own markers is
   left alone on a second pass; text an agent wrote to look like a marker protects nothing.
4. **The trial folder is untrusted input.** A link is refused, sizes are bounded (10 MiB for a
   trajectory, 5 MiB for the others), JSON nested more than 64 levels is refused, a trajectory
   must be ATIF 1.0 to 1.8, and anything refused is recorded as an `unavailable` artifact with
   the reason. One bad file never costs the other three.
5. **Reading the text must stay cheap whatever it says.** Every redaction pattern is written to
   run in one pass, and a test feeds each one the input built to slow it down. JSON is stored
   compact, so a stored file is never larger than its source. A NUL or half a surrogate pair,
   which the database cannot hold, is replaced on the way through.
6. **Trace events are not a table.** The redacted trajectory is stored once; a page of steps is
   parsed from it on request, and only the counts failure analysis reads are taken at ingest.
7. **Evidence is stored in the same transaction as the result, in savepoints of its own.** The
   artifacts, the failure labels and the policy results are stored one by one. If one part
   cannot be stored the others still are, the scores always are, and policy results that
   cannot be stored are recorded as unavailable instead of going missing.

## Consequences

- A credential an agent showed does not reach the database, the artifact store or a response
  (`tests/test_security.py`, and on real containers `tests/test_e2e_evidence.py`).
- The grader's completion tokens are removed from stored verifier output. Without that, the
  new evidence endpoints would have served the token of every task to anything that can reach
  the API.
- **Limits, stated plainly.** The raw trial folder stays on this machine's disk under
  `.data/jobs/`, unredacted; it is not served. A secret that is encoded, split across strings,
  or neither shaped like a key nor known to the worker is not found. A lower-case
  `password=...` in free text is left alone, because it cannot be told from ordinary code. The
  stored diff is for reading: a redacted line may no longer apply as a patch. A page of a large
  trajectory re-reads and re-parses the whole file.
- Redaction is lossy and cannot be undone from the store. That is the point, and it is why the
  raw folder is kept locally instead of being rewritten.
- The independent security review found how much one string could do here: a run of capitals
  that stalled a worker slot for hours and stalled it again after a restart, a single odd
  character that rolled back all of an attempt's evidence, and a nested file that grew 450
  times on its way to disk. Decisions 4, 5 and 7 are what closed them.

## Alternatives

- **Redact when serving.** Rejected: every new reader (an export, a judge in M6) would have to
  remember to do it, and the database would hold the secrets in the meantime.
- **A table of trace events.** Rejected for now: nothing queries across events yet, and a
  second copy of every step would be a second place to redact and keep consistent.
- **Rewrite the raw trial folder in place.** Rejected: it destroys the only unredacted record,
  and a false positive could never be checked against the original.
