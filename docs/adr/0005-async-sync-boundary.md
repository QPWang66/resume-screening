# 0005. Sync routes in the threadpool, async only where the LLM is awaited

Status: Accepted, 2026-12-01

## Context

FastAPI runs `async def` routes on the event loop and plain `def` routes in a threadpool. The
prototype declared almost every route `async def`, including ones that only read SQLite or parsed
uploaded PDFs. Those blocking calls ran on the loop, so a slow PDF parse froze every other
request, including the progress polling the UI does during a run.

The database layer is synchronous SQLModel on SQLite. The LLM SDKs are used through their async
clients, because scoring makes several calls at once.

## Decision

Pick the kind of route by what it waits on:

- **Plain `def`** for every route that does not await anything: session list and detail,
  results, candidate detail and review, upload, import, process, delete, CSV export, report,
  resume download, and reading or saving LLM settings. FastAPI runs them in its threadpool, so a
  blocking parse or query never stalls the loop.
- **`async def`** only for routes that await an LLM call: start (draft criteria), refine
  criteria, interview questions, model listing and the two LLM status checks. The first three
  also touch the database: a few short SQLite reads and one commit, run on the loop. That is
  accepted and written down here rather than hidden: on a local SQLite file these take
  milliseconds.
- **The scoring worker** ([0003](0003-durable-in-process-job-queue.md)) also runs on the loop and
  commits after each resume. The commit is small, and the LLM calls in flight are awaited, not
  blocked.
- SQLite runs in WAL mode, so the threadpool's reads (the polling results screen) do not wait for
  the worker's writes. The engine is created with `check_same_thread=False` because one engine
  serves the threadpool and the loop; each request and each job still gets its own session.

## Consequences

- No route parses files or runs queries on the loop except the short calls named above. A long
  upload no longer delays the progress screen.
- The rule is visible in the code: `async` means "this awaits the model".
- If the database moved off the local disk (a network database, or a slow shared drive), the
  on-loop calls in the LLM routes and the worker would need to move to a thread
  (`run_in_threadpool`) or to an async driver. That is the trigger to revisit this record.
- The threadpool has a default size of 40; one user cannot exhaust it.

## Alternatives considered

- **Async all the way down** (SQLAlchemy async engine with `aiosqlite`). Removes the exception,
  but doubles the database surface (async sessions, lazy-loading rules, a second driver) for
  calls that already take milliseconds. SQLModel's async support is also thin.
- **Wrap every database call in `run_in_threadpool` inside the async routes.** Correct, but adds
  noise to three services and the worker to save a few milliseconds of loop time.
- **Sync LLM clients, called from threads.** Keeps everything `def`, but scoring would need a
  thread per concurrent call instead of cheap coroutines, and the worker would lose the
  structured cancellation it gets from asyncio.
