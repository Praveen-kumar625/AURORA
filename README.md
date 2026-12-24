# AURORA Resume Hunter

> One master resume. Every job, a resume made for that job.

**Built by Praveen Kumar Jayswal** · Minor Project I (CS-508), Baderia Global Institute of Engineering and Management, Jabalpur

[![Live](https://img.shields.io/badge/live-aurora--liard--three.vercel.app-0E7A6B)](https://aurora-liard-three.vercel.app)
[![Backend](https://img.shields.io/badge/backend-Render-46E3B7)](https://aurora-backend-ncsx.onrender.com)
[![Version](https://img.shields.io/badge/version-1.4.0-blue)](https://github.com/Praveen-kumar625/AURORA)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Live:** https://aurora-liard-three.vercel.app
**Backend:** https://aurora-backend-ncsx.onrender.com

---

## The Problem

One generic resume is sent to every company. ATS software rejects it because the required keywords are missing. Making a separate resume for every job takes many hours.

## The Solution

AURORA reads your master resume and the job description together. AI prepares a tailored resume for that job only, without adding any false information. You see exactly what changed, edit anything, download PDF, and track the application.

## Features

- **AI Resume Tailoring** — Job description in, tailored resume out, with diff view
- **Multi-LLM** — OpenAI, Anthropic Claude, Google Gemini, Ollama, any OpenAI compatible API
- **Resume Builder** — Drag and drop sections, templates, live A4 preview, photo CV
- **Cover Letter and Outreach** — AI cover letter and recruiter message for each job
- **Interview Preparation** — AI generated questions for the role
- **Application Tracker** — Kanban board, Applied to Offer
- **8 Languages** — English, Spanish, Chinese, Japanese, Portuguese, French, Korean, Arabic
- **PDF Export** — Print ready PDF with proper page breaks
- **Agent Mode** — Claude Code, Codex, Cursor as AI backend
- **Privacy First** — Local data by default, encrypted API keys, no tracking

## Tech Stack

| Part | Technology |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS v4 |
| Backend | FastAPI, Python, LiteLLM, Pydantic, SQLAlchemy |
| Database | SQLite / PostgreSQL |
| Deployment | Vercel (frontend), Render (backend) |
| Testing | Vitest, Playwright |

## Architecture

```
User → Next.js Frontend (Vercel) → FastAPI Backend (Render)
     → LiteLLM → AI Model → Database → Tailored Resume / PDF
```

## Project Structure

```
AURORA/
├── apps/
│   ├── frontend/   Next.js application
│   └── backend/    FastAPI application
└── README.md
```

## Run Locally

Frontend:
```bash
cd apps/frontend
npm install
npm run dev
```

Backend:
```bash
cd apps/backend
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Set your LLM API key in the backend environment before using AI features.

## Honest Limits

- AI features need an LLM API key
- Free hosting may take time to start after inactivity
- Cloud AI models need internet connection

## Future Scope

- Automatic job search and one click apply
- Hindi language support
- Mobile application
- College placement cell dashboard

## Author

**Praveen Kumar Jayswal**
- GitHub: https://github.com/Praveen-kumar625
- LinkedIn: https://www.linkedin.com/in/praveen-kumar-jayswal-7b532226b
- Portfolio: https://praveen-kumar-jayswal.vercel.app

## Licence

MIT
