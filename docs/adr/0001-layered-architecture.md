# 0001. Layered backend with one dependency rule

Status: Accepted, 2026-12-01

## Context

The backend began as a prototype: a 550-line route module that parsed requests, called the LLM,
read and wrote SQLite, tracked token usage and ran the scoring batch, all in one place. Statuses
were bare strings, JSON lived in string columns and was decoded wherever it was read, and the LLM
client was a module-level global that tests monkeypatched. Adding a feature meant touching the
route module; testing a rule meant standing up the whole app.

The app is still a single-user local tool, so the structure has to pay for itself in readability
and testability, not in deployment flexibility.

## Decision

Split `backend/app` into packages, each with one job, and allow imports in one direction only:

```
api  ->  services  ->  repositories  ->  db
              |
              +----->  llm
workers  ->  services
everything  ->  domain     (domain imports nothing from the app)
```

- `domain`: enums, the session state machine, Pydantic models for LLM output, `TokenUsage`,
  redaction, dedupe, evidence check. Pure functions and types, no I/O.
- `db`: engine, SQLModel tables, Alembic migrations.
- `repositories`: the only code that builds queries (services and the worker at most load a row
  by primary key). Repositories never commit.
- `llm`: the provider Protocol and its adapters, prompts, `structured_call` (see [0004](0004-llm-provider-protocol.md)).
- `services`: use cases (criteria, intake, processing, scoring, review, interview). They own the
  unit of work and commit.
- `workers`: the job worker that runs scoring (see [0003](0003-durable-in-process-job-queue.md)).
- `api`: routers, request/response schemas, the domain-error-to-HTTP mapping, middleware. Routes
  contain no SQL and never build HTTP errors; domain errors are mapped in one module.

`create_app(settings)` builds the object graph once and puts it on `app.state`; routes receive
services through small `Depends` functions in `app/api/deps.py`.

Only the LLM boundary gets an interface (a `Protocol`), because it has two real implementations.
Repositories are concrete classes: there is one database, and an interface with a single
implementation would be ceremony.

## Consequences

- Rules are tested without HTTP or a database: the state machine, redaction, dedupe, the
  evidence check and `TokenUsage` have plain unit tests. Services are tested against a real SQLite file with a fake
  LLM provider swapped in through the registry, not by monkeypatching imports.
- `mypy --strict` runs on the whole `app` package; ruff enforces the rest.
- One known exception to the rule: services build and return the response models defined in
  `app/api/schemas.py` (for example `UploadReport`, `ResultsView`). Those are plain Pydantic
  classes with no FastAPI import. A second, identical set of service-level DTOs mapped 1:1 onto
  them would add code without adding a boundary. If the API and the use cases ever diverge, the
  shared models move to `services`.
- The rule is held by review and by the package layout, not by a lint tool such as import-linter.
  At this size that is enough; it would be the next step if the codebase grew.
- More files than before. Each is small and named for what it does.

## Alternatives considered

- **Polish in place** (types, lint, tests over the old structure). Cheaper, but the route module
  would still mix HTTP, SQL and LLM calls, which is the first thing a reader opens.
- **Hexagonal / ports and adapters throughout**, with interfaces for every repository and a
  mapping layer between ORM rows and domain entities. Correct in a large system; here it would be
  abstractions with one implementation each.
- **Feature folders** (`sessions/`, `candidates/`, each with its own routes, service and queries).
  Reasonable, but scoring, the worker and the LLM boundary cut across every feature, so the
  layers are the clearer seam for this app.
