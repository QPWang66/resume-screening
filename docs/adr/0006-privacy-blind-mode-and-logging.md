# 0006. Privacy: blind mode, nothing personal in logs, keys stay put

Status: Accepted, 2026-12-01

## Context

Resumes are personal data. The app sends resume text to an LLM, stores it in SQLite and writes
logs that end up in terminals, bug reports and container log drivers. It also holds an API key
that can spend money, and it has no login: it runs on one person's machine.

Logs are the easiest leak to miss. A validation error prints the input it rejected, a failed SQL
statement prints its parameters, an unparseable model reply quotes the resume it was reading.

## Decision

**Blind screening (opt-in per session, best effort).** `redact_pii` replaces the name found in
the first lines, email addresses, links and phone numbers with placeholders before the scoring
model reads a resume. The interview-question prompt gets the same redacted text, and the evidence
check compares quotes against the text the model actually saw. The pool summary never receives
resume text or filenames, only scores, verdicts, one-liners and concerns.

**Nothing personal in logs.**
- Resume text and raw model output are never logged. An unusable reply is logged as error type,
  provider, model, length and attempt; the retry hint sent back to the model names field paths,
  not values ([0004](0004-llm-provider-protocol.md)).
- Errors leave the LLM layer `from None` (`LLMBadOutput`, and `LLMUnavailable` from both
  adapters), so a logged traceback cannot carry the rejected reply, or an SDK error whose body
  echoes the request. Expected failures (provider unreachable, unusable reply) are logged by
  exception type without a traceback; scoring failures by type and candidate ID.
- PDF, OCR and Word parser failures are logged by exception type. The warning the reviewer sees
  is a fixed message, never the parser's own text, which can quote the file.
- The SQLAlchemy engine is created with `hide_parameters=True`: a failed statement, and the job
  crash that logs it, shows the SQL but not the bound values, which can be resume text.
- HTTP error bodies are the domain message only (`{"detail": ...}`), never a traceback.

**Request IDs that can be trusted.** Every log line carries a request ID. An inbound
`X-Request-ID` is reused only if it matches `^[A-Za-z0-9._-]{1,64}$`; otherwise a new one is
minted. A client cannot inject log lines or bloat them. The ID is echoed in the response (and
exposed through CORS) so a user can quote it in a bug report.

**The API key goes only where it was meant to go.** It is saved in `data/llm_settings.json`
(gitignored, like the rest of `data/`) and returned masked. The "list models" endpoint accepts a
`base_url` from the query string; the stored key is sent only to the URL it was saved with,
never to one a caller names, and a key saved for one provider is never reused for another.

**Network exposure.** `START.bat` binds the server to `127.0.0.1:8000`. Docker publishes the
backend on `127.0.0.1:8000` and the nginx UI, which proxies `/api`, on `127.0.0.1:3000`, so
neither port reaches the API from the network. There is no authentication, and the README says
not to expose the app without adding it.

## Consequences

- Tests assert that resume text and raw replies do not appear in captured logs, that SQL errors
  hide parameters, that bad request IDs are replaced, and that a stored key is not sent to a
  query-supplied URL.
- Debugging a bad model reply means reproducing it locally; the logs say that it failed and
  where, not what it said. That trade-off is deliberate.
- **Blind mode is best effort.** Addresses, postal codes, and names that are not on the first
  lines can survive; the UI and README say so. It reduces bias, it does not anonymise.
- Resume text is stored unencrypted in SQLite, and the API key in a plain JSON file, like a
  `.env` file. Both are protected by being on the user's machine, not by cryptography.
- Unexpected errors (a crashed scoring job, a failed job claim) are still logged with a
  traceback, because that is what makes them fixable. The rules above cover the errors the app
  raises; a traceback from a bug in a library is only as clean as that library's message.

## Alternatives considered

- **Log raw replies at DEBUG.** Useful when tuning prompts, but DEBUG gets switched on to chase a
  bug and then the data is in the logs. Prompt work happens with test fixtures instead.
- **A log-scrubbing filter** that redacts emails and phone numbers from every record. It catches
  patterns, not resume prose, and makes the logs look safe when they are not.
- **NER-based redaction** (spaCy or a cloud PII service). Better recall on names and addresses,
  but a heavy model download for a double-click app, or another service that receives resumes.
- **Encrypting the database.** The key would sit on the same disk. Worth it once the app is
  hosted for several users.
