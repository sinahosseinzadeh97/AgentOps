# ADR 0005: Synchronous API endpoints share one service layer with the worker

Date: 2026-12-03. Status: accepted on 2026-12-03. It departs from a house rule, so the
decision was Sina's; he delegated it, and the recommendation below was kept.

## Context

The house FastAPI rule asks for `async def` endpoints with async database
clients. The worker is built on threads and subprocesses, which are
synchronous, and the same service functions (`experiments.py`, `tasks.py`) are
called from the API, the worker and the command line.

## Decision

Endpoints are plain `def` functions using synchronous SQLAlchemy sessions.
FastAPI runs such endpoints in its thread pool, so nothing blocks the event
loop, which is the harm the rule exists to prevent. Each service function has
one implementation.

The other parts of the rule are followed: the app is built by `create_app()`,
routes are thin and call services, sessions come from a dependency, response
models are declared, and CORS origins come from settings.

## Consequences

- No service logic is written twice, and tests call the same code the API does.
- Each in-flight request holds a thread. That is ample for a single-user tool.
- The live event stream planned for M3 will be the one `async def` endpoint, and
  it must not call synchronous database code directly.

## Alternative

Async everywhere: an async engine, async services, and a worker rewritten around
`asyncio` subprocesses. It is one consistent model, at the cost of redoing the
worker's process handling and making the command line async too. Worth
revisiting if live streaming grows beyond one endpoint.
