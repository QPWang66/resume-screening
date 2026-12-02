# 0004. LLM providers behind a Protocol; validated structured output

Status: Accepted, 2026-12-01

## Context

The app asks a model for JSON in five places: draft criteria, refine criteria, score a resume,
summarise the pool, suggest interview questions. It supports two kinds of provider: Anthropic,
and any OpenAI-compatible server (Ollama, LM Studio, vLLM), switchable at runtime from the
Settings dialog.

Before, a global client object returned parsed dicts, and callers read them with `result.get(...)`
and hoped. A reply with a missing field or a fenced code block failed somewhere downstream, the
failure logged the model's raw reply (which can quote the resume), and token accounting was
copied into four places.

## Decision

- **One seam.** `LLMProvider` is a `typing.Protocol` with three methods: `complete_json(system,
  user, cache_system)` returning `(text, TokenUsage)`, `list_models()` and `health()`. Two real
  adapters implement it: `AnthropicProvider` and `OpenAICompatibleProvider`. Nothing else in the
  app imports a vendor SDK.
- **One place where text becomes data.** `structured_call(provider, system, user, schema)` strips
  code fences, parses JSON and validates it against a Pydantic model from `app/domain/models.py`.
  If that fails it retries **once**, appending a hint built from the error type and field paths
  only (never the values). A second failure raises `LLMBadOutput`.
- **Raw output never reaches the logs.** An unusable reply is logged as error type, provider,
  model, reply length and attempt number. `LLMBadOutput` is raised `from None`, because a chained
  Pydantic `ValidationError` prints the offending input in any traceback that logs it.
- **Lenient where the reply is still usable.** `ScoreResult` rounds a float score, turns `null`
  lists and one-liners into empty ones, and drops list items that are not text. The verdict
  (`passed_dealbreakers`) and a 0 to 100 score stay required. These are the replies the old code
  stored without complaint; rejecting them would have made a working pipeline flaky.
- **Transport retries belong to the SDKs.** Both clients are built with `max_retries`
  (`LLM_MAX_RETRIES`) and `timeout` (`LLM_TIMEOUT_SECONDS`). Their errors become
  `LLMUnavailable`, which the API maps to `502` with a message the user can act on. There is no
  hand-rolled retry loop.
- **Usage is a value.** `TokenUsage` is a frozen dataclass with `__add__`; a retry's usage is
  added to the first call's, and sessions accumulate with `session.add_usage(...)`.
- `LLMRegistry` (one per app, on `app.state`) holds the active configuration, rebuilds the
  provider when settings change, and lets tests install a fake provider.

## Consequences

- Every LLM task is a short function in `app/llm/tasks.py`: format a prompt, call
  `structured_call` with a schema, return a typed model. Services never see JSON text.
- Tests use a `FakeLLMProvider` that replays canned replies, including fenced, invalid and
  wrongly shaped ones. Every test starts with a provider that refuses to run. Before the suite
  imports the app it points `RESUME_SCREENER_ENV_FILE` at a file that doesn't exist and clears the
  settings variables inherited from the shell, so no `Settings()` in the run reads the developer's
  `.env` or holds an API key (a test checks this): a test cannot call a real API by accident.
- A third provider is one adapter class with three methods.
- Prompt caching stays an Anthropic detail behind `cache_system=True` (the criteria are the
  shared system prompt across a batch). The OpenAI-compatible adapter ignores it (caching there
  is automatic or absent) and asks for JSON mode instead.
- The corrective retry can double the cost of a bad reply. In practice it is rare, and it is
  counted in the session's token usage.

## Alternatives considered

- **LangChain or LiteLLM.** Either would cover both providers, but brings a large dependency and
  its own abstractions for what is two small adapters and one validation function.
- **Provider-native schema enforcement** (tool use, JSON-schema response formats). Stronger
  guarantees on Anthropic and OpenAI, but local OpenAI-compatible servers support it unevenly. Validation on
  our side works with every provider and can be tightened per adapter later.
- **Strict schemas, no leniency.** Cleaner models, but they would fail replies that were fine
  before the restructure.
