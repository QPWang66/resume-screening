# Architecture decision records

Short records of the decisions that shaped the backend: what the situation was, what was decided,
what it costs, and what else was considered. Each one is meant to be read in a couple of minutes.
[ARCHITECTURE.md](../../ARCHITECTURE.md) shows how the pieces fit together.

| # | Decision | Status |
|---|---|---|
| [0001](0001-layered-architecture.md) | Layered backend with one dependency rule | Accepted |
| [0002](0002-sqlite-and-alembic.md) | Keep SQLite; add Alembic with an idempotent baseline | Accepted |
| [0003](0003-durable-in-process-job-queue.md) | Durable scoring jobs in a database table, run in-process | Accepted |
| [0004](0004-llm-provider-protocol.md) | LLM providers behind a Protocol; validated structured output | Accepted |
| [0005](0005-async-sync-boundary.md) | Sync routes in the threadpool, async only where the LLM is awaited | Accepted |
| [0006](0006-privacy-blind-mode-and-logging.md) | Privacy: blind mode, nothing personal in logs, keys stay put | Accepted |

New records copy the sections of an existing one: Context, Decision, Consequences, Alternatives
considered. A decision that is replaced gets a new record; the old one is marked superseded, not
edited.
