# ADR 0010: Trial phases reach the page through a file, the worker, a table and one event stream

Date: 2026-12-03. Status: accepted.

## Context

A trial takes seconds to minutes, and an experiment many trials. The page should show which
phase each running attempt is in without anyone guessing from elapsed time. Harbor runs as a
subprocess (ADR 0001), the API never touches Docker or Harbor's files, and ADR 0005 allows
exactly one `async` endpoint.

## Decision

1. **Harbor reports its own phases.** A small job plugin (`harbor_ext/live_plugin.py`, loaded
   with `--plugin`) appends one JSON line per trial event to a file beside the job's log. It
   catches every error: Harbor awaits a hook without a guard, and a monitor must never cost a
   trial.
2. **The worker relays.** While it waits for Harbor it reads the lines written since its last
   look and inserts them into `attempt_event`. It also records how the try ended (`finished`,
   `infra_failed`, `cancelled`, `requeued`) in the transaction that ends it. An event happens
   once per try, so the same line relayed twice changes nothing; a recovering worker simply
   starts from the top of the file. Relaying never raises.
3. **One endpoint streams.** `GET /experiments/{id}/events` is server-sent events. It sends
   every event so far, then polls the table once a second from a thread, with a session of its
   own for each poll. It ends with an `end` event once the experiment has left its live states
   and none of its attempts is pending or running: a cancelled experiment is marked at once,
   while its running trial is still being stopped, and that trial's last events belong to the
   stream.
4. **Lifecycle events are a table; trace events are not** (ADR 0007). A try has about eight
   phases, the worker has to hand them to another process, and they are evidence in their own
   right: when the agent started and when grading began.

## Consequences

- Phases on the page come from Harbor, with Harbor's timestamps.
- The stream keeps no cursor: every poll reads all of the experiment's events and sends the
  ones not sent yet, and a client that reconnects gets everything again and must apply events
  idempotently. An id handed out before another transaction commits can become visible later
  than a higher one, so "everything after id N" would lose events. At about eight events per
  try this is a few thousand small rows for the largest experiment the queue accepts.
- The delay is at most the worker's one-second poll plus the endpoint's.
- The page still polls the experiment as a fallback when the stream cannot connect.
- A closed connection is noticed at the next write, at most one heartbeat (15 seconds) later.

## Alternatives

- **The API tails Harbor's files.** Rejected: the API would be reading a folder the worker
  owns and an agent can influence.
- **Postgres `LISTEN`/`NOTIFY` without a table.** Rejected: a page opened mid-run would have
  no history, and the worker would need a second way to say what phase an attempt is in.
- **WebSockets.** Rejected: nothing flows from the page to the server on this channel.
