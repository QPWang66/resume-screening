<div align="center">

# 📄 Resume Screener

**Describe the role in plain English. Drop in a stack of PDFs. Get a ranked shortlist with reasons.**

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.129-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Vite](https://img.shields.io/badge/Vite-7-646CFF?logo=vite&logoColor=white)
![Tailwind](https://img.shields.io/badge/Tailwind-4-06B6D4?logo=tailwindcss&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)
![Status](https://img.shields.io/badge/status-internal%20prototype-orange)

</div>

---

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

## 🏗️ How it works

```mermaid
flowchart LR
    U[👤 HR user] --> FE[React + Vite UI]
    FE -->|/api| BE[FastAPI]
    BE --> PDF[pypdf / Tesseract OCR]
    BE --> DB[(SQLite)]
    BE -->|criteria + scoring| LLM{LLM provider}
    LLM --> C[Anthropic Claude]
    LLM --> O[Ollama / OpenAI-compatible]
```

1. **Criteria:** JD + HR notes → LLM → human-readable rubric plus structured JSON. You refine it by chatting.
2. **Upload:** PDFs → extracted text, stored per session.
3. **Process:** a background task scores each resume against the locked criteria. The UI polls for progress.
4. **Results:** ranked by *passed dealbreakers*, then *final score*.

## 🚀 Quick start

### Option A: Windows, no setup (for HR users)

Double-click **`START.bat`**. On first run it installs Python if it's missing (via `winget`), sets up its components in `%LOCALAPPDATA%\ResumeScreener`, and opens **http://localhost:8000**. The app then asks for an Anthropic API key once and saves it in `data/llm_settings.json`. Plain-English steps are in [HOW TO START.txt](HOW%20TO%20START.txt).

**To share it:** run `make-share-zip.bat` and send `ResumeScreener.zip`. The zip holds committed files plus the built UI, so it never includes `.env`, `data/` (your key, database and uploads) or `resumes/`.

### Option B: Docker

```bash
cp .env.example .env      # edit to pick Claude or Ollama
docker-compose up -d --build
```

Open **http://localhost:3000**.

### Option C: Local dev

```bash
# Backend (http://localhost:8000, API docs at /docs)
cd backend
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example .env                           # then edit
uvicorn app.main:app --reload --port 8000

# Frontend (http://localhost:5173)
cd frontend
npm install
npm run dev
```

**Development:** `pip install -r backend/requirements-dev.txt` then `cd backend && python -m pytest tests -q`.

**Optional OCR for scanned PDFs:** `brew install poppler tesseract` / `choco install poppler tesseract`. It's already included in the Docker image.

## ⚙️ Configuration

All settings are environment variables (`.env`). The LLM settings can also be changed from the UI; those are saved in `data/llm_settings.json` and win over `.env`.

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `anthropic`, or `openai` for any OpenAI-compatible server |
| `LLM_MODEL` | `claude-sonnet-5-5` | Claude model ID, or an Ollama model name. Fable models are blocked. |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | Used by the `openai` provider |
| `ANTHROPIC_API_KEY` | — | Required for `anthropic` |
| `DATABASE_URL` | `sqlite:///../data/resume_screener.db` | |
| `UPLOAD_DIR` | `../data/uploads` | |
| `MAX_UPLOAD_MB` | `20` | Per-file limit |
| `SCORING_CONCURRENCY` | `5` | How many resumes are scored at the same time |
| `LLM_PRICE_INPUT_PER_MTOK` | unset | Copy from your provider's pricing page; unset shows token counts only |
| `LLM_PRICE_OUTPUT_PER_MTOK` | unset | Copy from your provider's pricing page; unset shows token counts only |
| `LLM_PRICE_CACHE_WRITE_PER_MTOK` | unset | Copy from your provider's pricing page; unset shows token counts only |
| `LLM_PRICE_CACHE_READ_PER_MTOK` | unset | Copy from your provider's pricing page; unset shows token counts only |

## 📁 Project layout

```
backend/
  app/
    api/         REST routes: screening, export, config
    services/    PDF extraction, batch processor, LLM client
    prompts/     criteria generation / refinement / scoring prompts
    models/      SQLModel tables
frontend/
  src/components/  upload → criteria chat → progress → results
docs/            PRD and plans
data/            SQLite DB + uploads (gitignored)
```

## 🔒 Privacy & security

Resumes are personal data. Handle them that way.

- **Local-first:** with Ollama, nothing leaves your machine. With Claude, resume text is sent to Anthropic's API.
- **No authentication:** this is a single-user, localhost tool. `START.bat` and Docker bind the API to `127.0.0.1` only. Don't expose it to a network without adding auth.
- Uploads are restricted to PDFs, size-capped, and stored under sanitized filenames.
- `.env`, `data/` (database, uploads, saved API key) and `resumes/` are all gitignored. Never commit candidate files or API keys.

> ⚠️ AI scores are a triage aid, not a hiring decision. A human should review every shortlist.

## ⚠️ Known limitations

- **Blind screening is best effort.** It removes names, emails, phone numbers and links. Addresses and postal codes aren't removed. Check the original resume if anything looks off.
- **"Also screen past applicants" imports from all past screenings.** Choosing which screenings to import from is planned.
- **Imported copies stay after their original screening is deleted.** When erasing a person's data, delete the screenings their resume was imported into too.

## 🗺️ Roadmap

- [x] Feature tests: `cd backend && python -m pytest tests -q` (needs `backend/requirements-dev.txt`)
- [ ] Tests for the scoring parser
- [x] Concurrent scoring for large batches
- [x] Pool summary, evidence check, duplicate detection and past-applicant rescreening
- [x] Interview questions, shortlist report, blind screening and audit stamp
- [ ] Choose which past screenings to import applicants from
- [ ] Persist LLM settings across restarts
- [ ] Auth for multi-user deployment
