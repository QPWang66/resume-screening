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
| 💸 **Cost-aware** | Prompt caching reuses the criteria across resumes on Claude, and token usage is tracked per session. |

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

### Option A: Docker (easiest)

```bash
cp .env.example .env      # optional: start.sh creates it; edit to pick Claude or Ollama
./start.sh                # Windows: double-click START.bat
```

Open **http://localhost:3000**. A non-technical walkthrough is in [docs/INSTALLATION_GUIDE.md](docs/INSTALLATION_GUIDE.md).

### Option B: Local dev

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

**Optional OCR for scanned PDFs:** `brew install poppler tesseract` / `choco install poppler tesseract`. It's already included in the Docker image.

## ⚙️ Configuration

All settings are environment variables (`.env`). The LLM settings can also be changed live from the UI.

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `anthropic`, or `openai` for any OpenAI-compatible server |
| `LLM_MODEL` | `claude-sonnet-5-5` | Claude model ID, or an Ollama model name. Fable models are blocked. |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | Used by the `openai` provider |
| `ANTHROPIC_API_KEY` | — | Required for `anthropic` |
| `DATABASE_URL` | `sqlite:///../data/resume_screener.db` | |
| `UPLOAD_DIR` | `../data/uploads` | |
| `MAX_UPLOAD_MB` | `20` | Per-file limit |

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
docs/            PRD and installation guide
data/            SQLite DB + uploads (gitignored)
```

## 🔒 Privacy & security

Resumes are personal data. Handle them that way.

- **Local-first:** with Ollama, nothing leaves your machine. With Claude, resume text is sent to Anthropic's API.
- **No authentication:** this is a single-user, localhost tool. Docker binds the API to `127.0.0.1` only. Don't expose it to a network without adding auth.
- Uploads are restricted to PDFs, size-capped, and stored under sanitized filenames.
- `.env`, the database, uploads and `resumes/` are all gitignored. Never commit candidate files or API keys.

> ⚠️ AI scores are a triage aid, not a hiring decision. A human should review every shortlist.

## 🗺️ Roadmap

- [x] Feature tests: `cd backend && python tests/test_features.py` (needs `httpx`)
- [ ] Tests for the scoring parser
- [ ] Concurrent scoring for large batches
- [ ] Persist LLM settings across restarts
- [ ] Auth for multi-user deployment
