# Architecture

Resume Screener is a single-user, local-first web app. One Python process serves the API, the
built React UI and a background worker that scores resumes with an LLM. Everything it stores
lives in one SQLite file and an uploads folder under `data/`.

This page shows how the parts fit. The reasons behind each choice are in the
[architecture decision records](docs/adr/README.md).

- [System context](#system-context)
- [Backend layers](#backend-layers)
- [A scoring run, including restart recovery](#a-scoring-run-including-restart-recovery)
- [Session lifecycle](#session-lifecycle)
- [Data model](#data-model)
- [The LLM boundary](#the-llm-boundary)
- [Errors, logging and privacy](#errors-logging-and-privacy)
- [Testing](#testing)

## System context

```mermaid
flowchart LR
    user(["Recruiter in a browser"])
    subgraph proc["One process: uvicorn app.main:app"]
        ui["Built React UI (static files)"]
        api["FastAPI routes under /api"]
        worker["JobWorker (asyncio task)"]
    end
    db[("SQLite: data/resume_screener.db")]
    files[("data/uploads")]
    llm{{"LLM provider"}}
    anthropic["Anthropic API"]
    local["OpenAI-compatible server: Ollama, LM Studio, vLLM"]

    user --> ui
    user --> api
    api --> db
    api --> files
    worker --> db
    api -->|"criteria, interview questions"| llm
    worker -->|"scoring, pool summary"| llm
    llm --> anthropic
    llm --> local
```

`START.bat` runs exactly this, bound to `127.0.0.1:8000`. The Docker setup puts the UI behind
nginx, published on `127.0.0.1:3000`, which proxies `/api` to the same backend (itself published
on `127.0.0.1:8000`). Both setups listen on localhost only: there is no authentication, so the
app must not be reachable from a network until some is added.

## Backend layers

```mermaid
flowchart TD
    api["api: routers, HTTP-only schemas, error mapping, middleware"]
    workers["workers: JobWorker"]
    services["services: use cases and the models they take and return"]
    repositories["repositories: every query"]
    llm["llm: LLMProvider Protocol, two adapters, structured_call, prompts"]
    db["db: engine, SQLModel tables, Alembic migrations"]
    domain["domain: enums, state machine, typed LLM output, TokenUsage, redaction, dedupe, evidence check"]

    api --> services
    api --> workers
    workers --> services
    services --> repositories
    services --> llm
    repositories --> db
    services -.-> domain
    llm -.-> domain
    repositories -.-> domain
    db -.-> domain
```

**The dependency rule:** imports point down the diagram, never up, and `domain` imports nothing
from the app. Every layer may use `domain` (dotted lines; the arrows from `api` and `workers` are
left out to keep the picture readable). `core` (settings, logging) sits beside all of this and
depends on nothing. `tests/test_architecture.py` fails the build on an import that points up.

| Package | Owns | Does not |
|---|---|---|
| `app/api` | HTTP: routing, validation, `response_model`s, mapping domain errors to status codes, the request-ID middleware | contain SQL, call vendor SDKs, or build HTTP errors |
| `app/services` | Use cases, the unit of work (they commit), and the request and response models they take and return | know about HTTP |
| `app/workers` | Claiming and running queued jobs, restart recovery | decide how a resume is scored |
| `app/repositories` | Queries for sessions, candidates and jobs | commit |
| `app/llm` | Provider adapters, prompts, turning model text into validated models | touch the database |
| `app/db` | Engine setup (WAL, foreign keys, hidden SQL parameters), tables, migrations | hold business rules |
| `app/domain` | Rules and types: state machine, enums, models, redaction, evidence check | do I/O |

`app/api/deps.py` is the per-request composition root: it opens the request's database session
and hands routes the services, the LLM registry and the worker. Each service builds its own
repositories ([ADR 0001](docs/adr/0001-layered-architecture.md)).

`create_app(settings)` in `app/main.py` builds the object graph once. Its lifespan creates the
engine, runs migrations, creates the `LLMRegistry`, and starts the `JobWorker`.

## A scoring run, including restart recovery

```mermaid
sequenceDiagram
    autonumber
    participant UI as Browser UI
    participant API as FastAPI routes
    participant DB as SQLite
    participant W as JobWorker
    participant R as ScoringRunner
    participant LLM as LLM provider

    UI->>API: POST /process
    API->>DB: session to queued, insert job row (one transaction)
    Note over API,DB: A partial unique index refuses a second active job (409)
    API->>W: wake()
    API-->>UI: 202 Accepted
    W->>DB: claim oldest queued job (guarded UPDATE ... RETURNING)
    W->>R: run(job)
    R->>DB: session to processing
    R->>LLM: score the first resume alone (writes the prompt cache)
    R->>LLM: score the rest, SCORING_CONCURRENCY at a time
    loop each result as it arrives
        R->>DB: save the score and counters, commit
    end
    UI->>API: GET /results every few seconds
    API-->>UI: progress and the scores so far

    Note over W,R: The server stops mid-run. The job row stays running.

    W->>DB: on start, re-queue running jobs as resumed (fail them after JOB_MAX_ATTEMPTS)
    W->>DB: claim the resumed job
    W->>R: run(job)
    R->>DB: keep candidates this run already scored (same criteria, since the request)
    R->>LLM: score only the remaining resumes
    R->>LLM: pool summary (scores and one-liners only, no resume text)
    R->>DB: session to completed
    W->>DB: job done
```

Details worth knowing ([ADR 0003](docs/adr/0003-durable-in-process-job-queue.md)):

- The worker runs on the server's event loop because the async LLM clients' connection pools
  belong to it. Each claimed job runs as its own task, so two sessions score in parallel.
- A resume whose scoring fails is marked "AI scoring failed" and skipped; the run continues. An
  unexpected error fails the job and moves the session to `failed`, so the UI never spins forever.
- Only resumed jobs skip finished candidates. A run the user starts rescores everyone.
- Known limits: a resume in flight at the crash is scored twice, and the LLM call cap is per job,
  so N concurrent sessions make up to N × `SCORING_CONCURRENCY` calls.

## Session lifecycle

The allowed transitions are one table, `TRANSITIONS` in `app/domain/state.py`. Anything else
raises `InvalidTransition`, which the API returns as `409 Conflict`.

```mermaid
stateDiagram-v2
    [*] --> draft: POST /start drafts the criteria
    draft --> queued: POST /process
    queued --> processing: worker claims the job
    queued --> failed: interrupted too many times
    processing --> completed: every resume handled
    processing --> failed: run crashed or interrupted too often
    processing --> queued: restart recovery
    completed --> queued: POST /process again
    completed --> criteria_updated: criteria refined
    criteria_updated --> queued: POST /process resets the scores
    failed --> queued: POST /process
```

While a session is `queued` or `processing`, refining its criteria, uploading, importing past
applicants, starting another run and deleting it are all refused with `409`. Uploading to a
completed session leaves its status alone.

## Data model

Four tables. Column names are the ones existing databases already had: JSON columns keep their
`_json` names in SQLite and appear without the suffix on the ORM classes (`category_scores` is
stored in `category_scores_json`). Statuses and decisions are stored as lowercase strings.

```mermaid
erDiagram
    screening_sessions ||--o{ candidates : "has"
    screening_sessions ||--o{ criteria_conversations : "has"
    screening_sessions ||--o{ jobs : "has"

    screening_sessions {
        string id PK
        string title
        string job_description
        string criteria_human_readable
        json criteria_json "structured criteria"
        int criteria_version "bumped on every refinement"
        string status "draft to completed, see lifecycle"
        bool blind_mode
        int total_resumes
        int processed_count
        int qualified_count
        int total_input_tokens "plus output and cache totals"
        json insights_json "pool summary"
        datetime created_at
    }
    candidates {
        string id PK
        string session_id FK
        string filename
        string stored_filename "name on disk"
        string original_text "extracted resume text"
        string text_hash "duplicate detection"
        string duplicate_of
        string imported_from_session
        bool passed_dealbreakers
        int final_score
        json category_scores_json "score, evidence, notes per category"
        json strengths_json
        json concerns_json
        string scored_model "audit stamp (provider and model)"
        int scored_criteria_version
        datetime processed_at
        string decision "shortlist, maybe or reject"
        string notes
    }
    criteria_conversations {
        int id PK
        string session_id FK
        string role "user or assistant"
        string message
        datetime created_at
    }
    jobs {
        string id PK
        string session_id FK "unique while queued or running"
        string status "queued, running, done, failed"
        bool resumed "keep scores from an interrupted run"
        int attempts
        string error
        datetime created_at
        datetime started_at
        datetime finished_at
    }
```

Migrations live in `app/db/migrations` and run on every start: `0001_baseline` (idempotent, so it
also upgrades databases made before migrations existed), `0002_jobs`, `0003_one_active_job`
([ADR 0002](docs/adr/0002-sqlite-and-alembic.md)).

## The LLM boundary

```mermaid
flowchart LR
    svc["services and ScoringRunner"] --> tasks["llm/tasks.py: one function per task"]
    tasks --> sc["structured_call(schema)"]
    sc --> prov["LLMProvider.complete_json"]
    prov --> anth["AnthropicProvider"]
    prov --> oai["OpenAICompatibleProvider"]
    sc -->|"valid"| model["typed model + TokenUsage"]
    sc -->|"invalid twice"| bad["LLMBadOutput: 502"]
    prov -->|"SDK error after its retries"| down["LLMUnavailable: 502"]
```

- Five tasks go through it: draft criteria, refine criteria, score a resume, summarise the pool,
  suggest interview questions. Each returns a Pydantic model from `app/domain/models.py`.
- `structured_call` strips code fences, parses and validates. On failure it asks once more,
  telling the model which fields were wrong (paths only, never values), then gives up.
- Transport retries and timeouts are the SDKs' own (`LLM_MAX_RETRIES`, `LLM_TIMEOUT_SECONDS`).
- `LLMRegistry` holds the active provider. The Settings dialog swaps it at runtime and saves the
  choice to `data/llm_settings.json`; tests install a fake provider through it.

See [ADR 0004](docs/adr/0004-llm-provider-protocol.md).

## Errors, logging and privacy

| Domain error | HTTP |
|---|---|
| `NotFound` | 404 |
| `Conflict`, `InvalidTransition` | 409 |
| `LLMUnavailable`, `LLMBadOutput` | 502 |
| `StorageError` (settings could not be saved) | 500 |
| Request body validation | 422 (FastAPI's default body) |

Error bodies are `{"detail": "<message>"}` with a message written for the user. The mapping is in
one place (`app/api/errors.py`); routes raise domain errors and never build HTTP errors.

Every log line carries a request ID (reused from a valid inbound `X-Request-ID`, otherwise
minted) and is written to stdout at `LOG_LEVEL`. Resume text, raw model output and SQL
parameters are kept out of the logs: LLM and parser failures are logged by exception type, LLM
errors drop the SDK error they wrap, and SQL errors hide their parameters. Only unexpected crashes
log a traceback. Blind mode redacts names, contact details and links before the
model reads a resume. See [ADR 0006](docs/adr/0006-privacy-blind-mode-and-logging.md).

Routes that only touch the database are plain `def` and run in FastAPI's threadpool; routes that
await an LLM are `async` ([ADR 0005](docs/adr/0005-async-sync-boundary.md)).

## Testing

`backend/tests` mostly mirrors the packages, with end-to-end feature tests at the top level.
Domain rules have plain unit tests. Repositories, services, the worker and the API run against a
real SQLite file migrated by the same Alembic code the app uses, with a fake LLM provider. Migrations are tested on fresh databases, on a schema left by the
pre-migration app, and on reruns. The worker's tests drive jobs to completion with
`run_until_idle()` and use barriers instead of sleeps, so they are deterministic.

CI (`.github/workflows/ci.yml`) runs ruff, `mypy --strict`, and the tests on Python 3.11 and
3.12 with a 95% total coverage gate and 85% for `domain` and `services`, then lints and builds
the frontend.
