# ⚡ AURORA

> **The world's #1 AI-powered resume optimization platform.**
> Built by **Praveen Kumar Jayswal** — a trillion times the best.

[![Version](https://img.shields.io/badge/version-1.4.0-blue.svg)](https://github.com/Praveen-kumar625/AURORA)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Frontend](https://img.shields.io/badge/frontend-Next.js%2016-black.svg)](https://nextjs.org)
[![Backend](https://img.shields.io/badge/backend-FastAPI-009688.svg)](https://fastapi.tiangolo.com)
[![AI](https://img.shields.io/badge/AI-LiteLLM-orange.svg)](https://litellm.ai)
[![Stars](https://img.shields.io/github/stars/Praveen-kumar625/AURORA?style=social)](https://github.com/Praveen-kumar625/AURORA)

---

## 🌟 What is AURORA?

**AURORA** is the ultimate, AI-powered resume tailoring platform that transforms your master resume into job-specific, ATS-optimized applications in seconds. No more generic resumes. No more missed opportunities. AURORA intelligently analyzes job descriptions, optimizes keywords, generates cover letters, prepares interview questions, and exports professional PDFs — all in one seamless experience.

Whether you're a fresh graduate or a seasoned professional, AURORA gives you the unfair advantage to land your dream job.

---

## 🚀 Key Features

### 🤖 AI-Powered Resume Tailoring
- Paste any job description → get a perfectly tailored resume in seconds
- Intelligent keyword injection and ATS optimization
- Real-time diff preview showing exactly what changed
- Maintains truthfulness — never fabricates experience

### 🧠 Multi-LLM Intelligence
- **OpenAI** (GPT-4o, GPT-4o-mini)
- **Anthropic** (Claude 3.5 Sonnet, Claude 3 Haiku)
- **Google** (Gemini 1.5 Pro, Gemini 1.5 Flash)
- **Ollama** (Local models — Llama 3, Mistral, etc.)
- **Any OpenAI-compatible API**
- Switch providers instantly without losing data

### 📝 Full Resume Builder
- Drag-and-drop section reordering
- Rich text editing with formatting controls
- Multiple professional templates (Single, Two-Column, Modern)
- Real-time paginated A4/Letter preview
- Photo CV support
- Custom sections support

### 📄 Cover Letter & Outreach
- AI-generated cover letters tailored to each job
- Recruiter outreach messages
- Interview preparation with AI-generated questions
- All saved per-resume, never lost

### 📊 Application Tracker
- Kanban board with 7 columns (Applied → Offer)
- Drag-and-drop application management
- Bulk operations and filtering
- Notes and status tracking per application

### 🌍 Multi-Language (8 Languages)
- English, Spanish, Chinese, Japanese, Portuguese, French, Korean, Arabic
- RTL support for Arabic
- UI and content language configured independently

### 🎨 Swiss International Design System
- Clean, professional, accessible interface
- Light theme optimized for readability
- WCAG 2.2 AA compliant
- Sharp, modern aesthetics with hardware-inspired UI elements

### 📑 Professional PDF Export
- Multiple templates with Swiss styling
- Print-optimized rendering
- Consistent fonts (Noto Sans/Serif/Mono)
- Page break optimization for Chromium

### 🤖 Agent Mode
- Use your own coding agent as the AI backend
- Claude Code, Codex, Cursor, Copilot integration
- No API keys needed — agent does the AI work
- AURORA saves, validates, and renders results

### 🔒 Privacy First
- All data stored locally by default
- API keys encrypted server-side
- No telemetry, no tracking
- Your resumes never leave your machine (unless you choose cloud LLM)

---

## 🏗️ Tech Stack

### Frontend
| Technology | Purpose |
|---|---|
| **Next.js 16** (App Router, Turbopack) | React framework with SSR |
| **React 19** | UI library |
| **TypeScript** (strict) | Type safety |
| **Tailwind CSS v4** | Styling (CSS-first config) |
| **Swiss Design System** | Custom design tokens & components |
| **Vitest** + Testing Library | Unit testing |
| **Playwright** | E2E browser testing |
| **Motion** (Framer Motion) | Animations |

### Backend
| Technology | Purpose |
|---|---|
| **FastAPI** | Python web framework |
| **Python 3.14** | Runtime |
| **SQLAlchemy** | ORM (SQLite/PostgreSQL) |
| **LiteLLM** | Multi-provider LLM gateway |
| **Pydantic** | Data validation |
| **Playwright** | PDF rendering |
| **MCP Server** | Agent integration protocol |

---

## 📁 Project Structure

```
AURORA/
├── apps/
│   ├── frontend/              # Next.js 16 application
│   │   ├── app/               # App Router pages
│   │   ├── components/        # React components
│   │   ├── lib/               # Utilities & API clients
│   │   ├── messages/          # i18n translations (8 languages)
│   │   ├── tests/             # Vitest test suite
│   │   └── e2e/               # Playwright E2E tests
│   └── backend/               # FastAPI application
│       ├── app/               # Application code
│       │   ├── routers/       # API endpoints
│       │   ├── services/      # Business logic
│       │   ├── models/        # Database models
│       │   └── prompts/       # LLM prompt templates
│       └── tests/             # pytest test suite
├── DESIGN.md                  # Design system documentation
├── docker-compose.yml         # Docker orchestration
├── Dockerfile                 # Container build
└── README.md                  # You are here
```

---

## ⚡ Quick Start

### Prerequisites
- **Node.js 24+** (for frontend)
- **Python 3.14+** (for backend)
- **npm** (comes with Node.js)

### 1. Clone the Repository
```bash
git clone https://github.com/Praveen-kumar625/AURORA.git
cd AURORA
```

### 2. Start the Backend
```bash
cd apps/backend
pip install -e .
uvicorn app.main:app --reload --port 8000
```
Backend runs at http://127.0.0.1:8000

### 3. Start the Frontend
```bash
cd apps/frontend
npm install
npm run dev
```
Frontend runs at http://127.0.0.1:3000

### 4. (Optional) Docker
```bash
docker-compose up --build
```

---

## 🛠️ Development

### Frontend Commands
| Command | Description |
|---|---|
| `npm run dev` | Start dev server (Turbopack) |
| `npm run build` | Production build |
| `npm run lint` | Lint + format check |
| `npm run typecheck` | TypeScript type checking |
| `npm run test` | Run Vitest test suite |
| `npm run test:e2e` | Run Playwright E2E tests |
| `npm run guard` | Swiss design drift report |

### Backend Commands
| Command | Description |
|---|---|
| `pytest` | Run test suite |
| `ruff check .` | Lint Python code |
| `uvicorn app.main:app --reload` | Dev server |

---

## 🎯 Configuration

### LLM Setup
1. Open Settings in the app
2. Choose your provider (OpenAI, Anthropic, Google, Ollama, etc.)
3. Enter your API key
4. Select a model
5. Test the connection

### Agent Mode
1. Install Claude Code, Codex, or Cursor
2. Set provider to "Agent" in Settings
3. The agent does AI work; AURORA handles everything else

### Environment Variables
```env
# Frontend (.env.local)
NEXT_PUBLIC_API_URL=/
BACKEND_ORIGIN=http://127.0.0.1:8000

# Backend (.env)
DATABASE_URL=sqlite:///./aurora.db
ENCRYPTION_KEY=your-secret-key
```

---

## 🧪 Testing

### Frontend
```bash
cd apps/frontend
npm run test          # Vitest (unit + component)
npm run test:e2e      # Playwright (browser)
npm run typecheck     # TypeScript
npm run lint          # Oxlint + Oxfmt
```

### Backend
```bash
cd apps/backend
pytest                # pytest
```

---

## 📊 API Documentation

Once the backend is running, visit:
- **Swagger UI**: http://127.0.0.1:8000/docs
- **ReDoc**: http://127.0.0.1:8000/redoc
- **OpenAPI JSON**: http://127.0.0.1:8000/openapi.json

---

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

---

## 📜 License

MIT License — Copyright (c) 2026 **Praveen Kumar Jayswal**

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

---

## 👨‍💻 Author

**Praveen Kumar Jayswal**

- 🐙 GitHub: [@Praveen-kumar625](https://github.com/Praveen-kumar625)
- ⭐ AURORA: [Praveen-kumar625/AURORA](https://github.com/Praveen-kumar625/AURORA)
- 💖 Sponsors: [github.com/sponsors/Praveen-kumar625](https://github.com/sponsors/Praveen-kumar625)
- 💬 Discord: [dsc.gg/aurora](https://dsc.gg/aurora)

---

## 🙏 Acknowledgments

- Built with love and an obsession for quality
- Swiss International Style design inspiration
- The open-source community

---

<div align="center">

**AURORA — A trillion times the best.**

*Made with ❤️ by Praveen Kumar Jayswal*

</div>
