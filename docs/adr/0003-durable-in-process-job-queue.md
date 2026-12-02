# 0003. Durable scoring jobs in a database table, run in-process

Status: Accepted, 2026-12-01

## Context

Scoring a pile of resumes takes minutes: one LLM call per resume, a few at a time. It used to run
as a FastAPI background task started by `POST /process`. If the server stopped mid-run (window
closed, laptop asleep, crash), the work was lost and the session stayed `processing` forever, so
the UI spun with no way out. Two quick clicks on "Process" could also start two runs of the same
session.

The constraints from [0002](0002-sqlite-and-alembic.md) still hold: one process, SQLite, nothing
extra to install.

## Decision

Make a scoring run a row in a `jobs` table and run it with an asyncio worker inside the server.

- **Request.** `POST /process` checks the session's state, resets scores if the criteria changed,
  moves the session to `queued` and inserts a `jobs` row, all in one transaction, then returns
  `202` and wakes the worker.
- **One run per session, enforced by the database.** A partial unique index
  (`uq_jobs_active_session` on `session_id WHERE status IN ('queued','running')`) refuses a second
  active job, however the requests interleave. The service turns that into a `409`.
- **Claim.** The worker claims the oldest queued job with one guarded
  `UPDATE ... WHERE status = 'queued' RETURNING id`, so two claimers can never take the same row.
  Each claimed job runs as its own task, so two sessions score in parallel; within a job a
  semaphore allows `SCORING_CONCURRENCY` LLM calls at once. Progress is committed per resume.
- **Restart recovery.** On startup, before claiming, the worker re-queues jobs left `running`
  and marks them `resumed`. A job that has already been claimed `JOB_MAX_ATTEMPTS` times is
  failed instead ("Interrupted too many times") and its session moves to `failed`, so a resume
  that crashes the process cannot loop forever. A session that is `queued` or `processing` with
  no active job (left by the old runner) gets a new resumed job.
- **Resumed jobs skip finished work.** A resumed job keeps every candidate the interrupted run
  itself scored: the current criteria version, scored at or after the run was requested
  (`criteria_locked_at`). A run the user starts rescores everyone, as before, so re-running after
  switching models still rescores, even if that re-run is interrupted and resumed.
- **Shutdown.** The lifespan cancels the worker and its tasks; their rows stay `running` and are
  picked up by the next start's recovery.
- The worker lives on the server's event loop on purpose: the async LLM clients' pooled
  connections belong to that loop.

## Consequences

- Closing the app mid-run loses at most the resumes that were in flight; the next start finishes
  the rest without being asked. Tests cover interruption, resume, the attempt limit, orphaned
  sessions and parallel sessions deterministically (`run_until_idle`, barriers instead of sleeps).
- Delivery is at-least-once per resume: a resume in flight when the process died is scored again,
  and that LLM call is paid for twice.
- **No global cap on LLM calls.** The limit is per job, so N sessions running at once make up to
  N × `SCORING_CONCURRENCY` concurrent calls. With one user this has not mattered; a shared
  semaphore across jobs is the fix if it does.
- One server process only. A second process would run recovery on start and re-queue the first
  one's running jobs. `uvicorn` is started with a single worker everywhere (`START.bat`, Docker).
- The worker polls every two seconds as a fallback; `wake()` makes a fresh request start at once.

## Alternatives considered

- **Celery or RQ with Redis.** The standard answer for background jobs, and the right one for many
  workers on many machines. Here it means a broker to install and keep running next to a
  double-click app, for a queue that rarely holds more than one job.
- **Keep FastAPI `BackgroundTasks`.** No new code, but not durable and no duplicate protection;
  the bugs above stay.
- **A thread or process pool.** Survives nothing more than the background task does, and the
  async LLM clients would need a second event loop.
- **Recover by rescoring everything.** Simpler, but a restart late in a large batch would throw
  away and pay again for most of the work.
