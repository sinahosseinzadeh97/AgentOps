# ADR 0004: The job queue is a Postgres table, and one worker runs on the host

Date: 2026-12-03. Status: accepted.

## Context

A job is one try of one attempt. The queue must never run an attempt twice at
once, must survive a crashed worker, and must support cancellation. The brief
suggested Redis with a job queue, and also said not to add a technology to make
the architecture look sophisticated. The unit of work is a container trial that
takes seconds to minutes, on one machine, for one user.

## Decision

- **The queue is the `job` table.** Enqueueing is idempotent: a unique key per
  attempt try, plus a partial unique index allowing one live job per attempt.
  Claiming uses `FOR UPDATE SKIP LOCKED`.
- **One worker process at a time**, enforced by a Postgres advisory lock, with a
  few slots (threads) inside it.
- **The worker runs on the host.** It is the component that drives Docker;
  running it in a container would mean mounting the Docker socket into it.
  Compose runs only Postgres.
- **Recovery is reconciliation at start, not leases and heartbeats.** Because
  only one worker can exist, any job still `running` when a worker starts is an
  orphan: its Harbor process is stopped, a result already written is kept, and
  the rest is requeued under a new try number.
- **Backpressure:** an experiment is refused when the queue already holds 500
  live jobs.

## Consequences

- One service fewer, and no dual write: a job and the results it produced
  change in the same database transaction.
- Throughput is bounded by one machine, which is the right bound here.
- This does not scale to workers on several hosts. That would need leases with
  heartbeats or a broker, and is out of scope.
- Found by the end-to-end tests: an advisory lock belongs to its connection, and
  a pooled connection outlives the code that used it. The worker releases the
  lock explicitly, and a test guards that.

## Alternatives

- **Redis with RQ, Celery or Arq.** A second store to keep consistent with
  Postgres, for no benefit at this scale.
- **Leases and heartbeats.** Needed only when several workers can run.
