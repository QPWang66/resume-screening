<div align="center">

# 📄 Resume Screener

**Describe the role in plain English. Drop in a stack of resumes. Get a ranked shortlist with reasons.**

[![CI](https://github.com/QPWang66/resume-screening/actions/workflows/ci.yml/badge.svg)](https://github.com/QPWang66/resume-screening/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.129-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)

</div>

Resume Screener turns a job description into screening criteria you can refine by chatting, then
scores a pile of PDF and Word resumes against them with an LLM (Anthropic Claude or any
OpenAI-compatible model, including local ones). Each candidate gets a dealbreaker verdict, a
score per category with quoted evidence, and a one-line summary; you mark a shortlist and export
it. It is a single-user tool that runs on your own machine: one Python process, one SQLite file,
started by double-clicking `START.bat`.

![Results dashboard of the demo screening: six fictional candidates ranked by dealbreakers and score](docs/images/results.png)

## ⏱️ Try it without an API key

A seed script adds one finished screening, "Senior Data Engineer", with six fictional candidates
and hand-written scores. No model is called. With Python 3.11+ and Node 22, from the repo root:

```bash
cd frontend && npm ci && npm run build && cd ..   # the backend serves the built UI
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m scripts.seed_demo                       # adds the demo to data/resume_screener.db
uvicorn app.main:app --port 8000
```

The same on Windows, in PowerShell:

```powershell
cd frontend; npm ci; npm run build; cd ..
cd backend
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m scripts.seed_demo
uvicorn app.main:app --port 8000
```

Open http://localhost:8000. Without a key configured the app asks for one; close the dialog and pick
**Senior Data Engineer** under Recent screenings. The results, candidate detail (one quote is
deliberately flagged by the evidence check), shortlist report and CSV export all work. The demo
has no original files, so "View PDF" reports that the file is missing. Running the seed script
again does nothing.

## ✨ What it does

| | |
|---|---|
| 💬 **Conversational criteria** | Paste a job description. The LLM drafts screening criteria, and you refine them by chatting ("drop the degree requirement", "weight SQL higher"). |
| 📥 **Bulk PDF + Word intake** | Drag in dozens of PDF or `.docx` resumes. PDF text comes from `pypdf`, scanned PDFs fall back to OCR (Tesseract), and Word files are read with `python-docx`. |
| ✅ **Shortlist workflow** | Mark each candidate Shortlist, Maybe or Reject, and add notes. Both are saved and included in the CSV export. |
| 🗂️ **Past screenings** | Every screening is listed on the home page with its role title. Reopen one where you left off, or delete it along with its uploaded resumes. |
| 🚦 **Dealbreakers first** | Each candidate is checked against hard requirements, then scored per category with strengths, concerns and highlights. |
| 🏆 **Ranked results** | A dashboard, a one-line summary per candidate, a detail view and CSV export. |
| 🔁 **Re-rank on change** | Edit the criteria after a run and re-score the same pile without re-uploading. |
| 🔌 **Bring your own model** | Use Anthropic Claude or any OpenAI-compatible endpoint (Ollama, LM Studio, vLLM). You can switch at runtime from the ⚙️ menu. |
| 💸 **Cost-aware** | Prompt caching reuses the criteria across resumes on Claude, and token usage is tracked per session. Set the price variables to see a cost in dollars. |
| 📊 **Pool summary** | After scoring, one short AI summary of the whole applicant pool: its overall shape, common gaps and standout candidates. |
| 🔎 **AI evidence check** | Every quote the AI gives as evidence is checked against the resume text. Quotes that can't be found are flagged in the candidate view. |
| 👯 **Duplicate detection** | Resumes with the same text in one screening are marked as duplicates of the first copy. |
| ♻️ **Rescreen past applicants** | Tick "Also screen past applicants" to score resumes from earlier screenings against the new role. Duplicates are skipped. |
| 🎤 **Interview questions** | Generate five job-related interview questions for a candidate that probe their concerns and any unverified claims. |
| 🖨️ **Shortlist report** | A printable one-page report of the shortlisted candidates with highlights, concerns and your notes. |
| 🙈 **Blind screening** | Best effort: names, emails, phone numbers and links are removed before the AI reads a resume. See Known limitations. |
| 🧾 **Audit stamp** | Each score records the model and criteria version that produced it. The CSV export has a "Scored By" column. |

## 🛠️ Engineering highlights

The reasoning behind each point is in [ARCHITECTURE.md](ARCHITECTURE.md) and the
[decision records](docs/adr/README.md).

- **Layers with one dependency rule.** `api → services → repositories / llm → domain`; routes
  hold no SQL, errors map to HTTP in one place, and the domain is pure and unit-tested.
  [ADR 0001](docs/adr/0001-layered-architecture.md)
- **Scoring survives a restart.** Runs are rows in a `jobs` table, claimed atomically by an
  in-process worker; a partial unique index allows one active run per session, and an
  interrupted run resumes without rescoring finished candidates. No Redis needed.
  [ADR 0003](docs/adr/0003-durable-in-process-job-queue.md)
- **Validated LLM output.** Two providers behind one `Protocol`; every reply is parsed into a
  Pydantic model, with one corrective retry and a clean `502` when the model can't comply.
  [ADR 0004](docs/adr/0004-llm-provider-protocol.md)
- **Migrations that respect existing data.** Alembic with an idempotent baseline upgrades
  databases from before migrations existed, in place, on startup.
  [ADR 0002](docs/adr/0002-sqlite-and-alembic.md)
- **Privacy by default.** Resume text, raw model output and SQL parameters are kept out of the logs;
  request IDs are validated; a stored API key is never sent to a caller-supplied URL.
  [ADR 0006](docs/adr/0006-privacy-blind-mode-and-logging.md)

Also: an explicit session state machine (illegal transitions are `409`s), sync routes in the
threadpool with `async` kept for LLM calls ([ADR 0005](docs/adr/0005-async-sync-boundary.md)),
`mypy --strict`, ruff, a 95% coverage gate, and CI on Python 3.11 and 3.12.

## 🚀 Quick start

### Option A: Windows, no setup (for HR users)

Double-click **`START.bat`**. On first run it installs Python if it's missing (via `winget`), sets up its components in `%LOCALAPPDATA%\ResumeScreener`, and opens **http://localhost:8000**. The app then asks for an Anthropic API key once and saves it in `data/llm_settings.json`. Plain-English steps are in [HOW TO START.txt](HOW%20TO%20START.txt).

**To share it:** run `make-share-zip.bat` and send `ResumeScreener.zip`. The zip holds committed files plus the built UI, so it never includes `.env`, `data/` (your key, database and uploads) or `resumes/`.

### Option B: Docker

```bash
cp .env.example .env      # edit to pick Claude or Ollama
docker compose up -d --build
docker compose exec backend python -m scripts.seed_demo   # optional: the demo screening
```

Open **http://localhost:3000**.

### Option C: Local dev

```bash
# Backend (http://localhost:8000, API docs at /docs)
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt                # runtime + test and lint tools
cp ../.env.example .env                            # then edit
uvicorn app.main:app --reload --port 8000

# Frontend (http://localhost:5173), from backend/
cd ../frontend
npm install
npm run dev
```

The database is created and migrated on startup. To run a migration by hand: `cd backend && alembic upgrade head`.

**Optional OCR for scanned PDFs:** `brew install poppler tesseract` / `choco install poppler tesseract`. It's already included in the Docker image.

## ⚙️ Configuration

All settings are environment variables (`.env`). The LLM settings can also be changed from the UI; those are saved in `data/llm_settings.json` and win over `.env`.

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `anthropic`, or `openai` for any OpenAI-compatible server |
| `LLM_MODEL` | `claude-sonnet-5-5` | Claude model ID, or an Ollama model name. Fable models are blocked. |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | Used by the `openai` provider |
| `ANTHROPIC_API_KEY` | — | Required for `anthropic` |
| `LLM_TIMEOUT_SECONDS` | `120` | Per LLM request |
| `LLM_MAX_RETRIES` | `3` | Retries on transport errors and rate limits, with backoff (done by the provider SDK) |
| `SCORING_CONCURRENCY` | `5` | How many resumes one screening scores at the same time |
| `JOB_MAX_ATTEMPTS` | `3` | How many times an interrupted scoring run is restarted before it is marked failed |
| `DATABASE_URL` | `sqlite:///../data/resume_screener.db` | |
| `UPLOAD_DIR` | `../data/uploads` | |
| `MAX_UPLOAD_MB` | `20` | Per-file limit |
| `LOG_LEVEL` | `INFO` | Logs go to stdout, each line tagged with its request ID |
| `RESUME_SCREENER_ENV_FILE` | `.env` | Which env file to read, relative to the working directory (a real environment variable, not read from the file) |
| `LLM_PRICE_INPUT_PER_MTOK` | unset | Copy from your provider's pricing page; unset shows token counts only |
| `LLM_PRICE_OUTPUT_PER_MTOK` | unset | Copy from your provider's pricing page; unset shows token counts only |
| `LLM_PRICE_CACHE_WRITE_PER_MTOK` | unset | Copy from your provider's pricing page; unset shows token counts only |
| `LLM_PRICE_CACHE_READ_PER_MTOK` | unset | Copy from your provider's pricing page; unset shows token counts only |

## 🧪 Testing and quality

From `backend/`, with `requirements-dev.txt` installed:

```bash
pytest                                  # all tests, with the 95% coverage gate
pytest --no-cov tests/workers           # one file or folder: skip the gate, which fails partial runs
ruff check . && ruff format --check .   # lint and formatting
mypy app                                # strict type checking
```

Frontend: `cd frontend && npm run lint && npm run build`. CI runs all of the above on pushes to
`main` and on pull requests. `pre-commit install` runs ruff on each commit.

Tests use a real SQLite file and a fake LLM provider; every test starts with a provider that refuses to call out.

## 📁 Project layout

```
backend/
  app/
    main.py        create_app(): wires settings, database, LLM registry and job worker
    api/           routes, HTTP-only schemas, error mapping, request-ID middleware
    services/      use cases (criteria, intake, processing, scoring, review, interview, export) and their DTOs
    workers/       JobWorker: claims queued scoring jobs, recovers interrupted ones
    repositories/  every database query (sessions, candidates, jobs)
    llm/           provider Protocol, Anthropic + OpenAI-compatible adapters, structured_call, prompts
    db/            engine, SQLModel tables, Alembic migrations
    domain/        enums, state machine, typed LLM output, TokenUsage, redaction, evidence check
    core/          settings and logging
  scripts/         seed_demo.py
  tests/           mirrors app/, plus end-to-end feature tests
frontend/
  src/components/  upload → criteria chat → progress → results
docs/
  adr/             architecture decision records
  PRD.md           original product requirements
data/              SQLite DB, uploads, saved LLM settings (gitignored)
```

## 🔒 Privacy & security

Resumes are personal data. Handle them that way.

- **Local-first:** with Ollama, nothing leaves your machine. With Claude, resume text is sent to Anthropic's API.
- **No authentication:** this is a single-user, localhost tool. `START.bat` serves on `127.0.0.1:8000`; Docker publishes the UI (which proxies `/api`) on `127.0.0.1:3000` and the backend on `127.0.0.1:8000`. Nothing listens beyond localhost. Don't expose it to a network without adding auth.
- **Nothing personal in logs:** resume text, raw model output and SQL parameters are kept out of the logs. LLM and file-parser failures are logged by error type only; unexpected crashes log a traceback ([ADR 0006](docs/adr/0006-privacy-blind-mode-and-logging.md) lists exactly what is covered).
- Uploads are restricted to PDF and Word files, size-capped, and stored under generated filenames.
- `.env`, `data/` (database, uploads, saved API key) and `resumes/` are all gitignored. Never commit candidate files or API keys.

> ⚠️ AI scores are a triage aid, not a hiring decision. A human should review every shortlist.

## ⚠️ Known limitations

- **Blind screening is best effort.** It removes names, emails, phone numbers and links. Addresses and postal codes aren't removed. Check the original resume if anything looks off.
- **"Also screen past applicants" imports from all past screenings.** Choosing which screenings to import from is planned.
- **Imported copies stay after their original screening is deleted.** When erasing a person's data, delete the screenings their resume was imported into too.
- **One server process.** The job worker assumes it is the only one; don't run `uvicorn` with several workers.
- **No global cap on LLM calls.** Each running screening makes up to `SCORING_CONCURRENCY` calls at once, so several screenings at once multiply that.
- **A restart re-scores the resumes that were in flight**, so those calls are paid for twice.

## 🗺️ Roadmap

- [x] Concurrent scoring for large batches
- [x] Pool summary, evidence check, duplicate detection and past-applicant rescreening
- [x] Interview questions, shortlist report, blind screening and audit stamp
- [x] LLM settings remembered across restarts
- [x] Layered backend, durable jobs, migrations, typed LLM output, CI
- [ ] Choose which past screenings to import applicants from
- [ ] A shared cap on concurrent LLM calls across screenings
- [ ] Auth for multi-user deployment

## License

[MIT](LICENSE)
