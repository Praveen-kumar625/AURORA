# Deploying the backend on Render — PDF export without Chromium

The frontend runs on Vercel and the backend on Render. PDF export is the
one feature that cares how the backend is hosted, because the exact
template layout is produced by headless Chromium rendering the frontend
print page (`apps/backend/app/pdf.py`). Render's **native Python** runtime
has no Chromium and no apt to install one, so there are two supported
backend shapes:

| | Native Python (`render.yaml`) | Docker (`Dockerfile.backend`) |
|---|---|---|
| PDF layout | Plain single-column, selectable text (`app/pdf_fallback.py`, stdlib only) | Exact frontend template, photo, colours |
| Chromium | None; never launched | Debian Chromium in the image |
| Build | `pip install -r requirements.txt` | Image build (slower, larger) |
| `PDF_RENDERER` | `fallback` | `auto` (set in the image) |

The root `Dockerfile` / `docker-compose.yml` (frontend + backend in one
image) are unchanged and remain the local/self-host path.

## `PDF_RENDERER` modes

Set on the backend only:

- `fallback` — never launch a browser; build the PDF from stored resume /
  cover-letter data. Use this on Render native Python.
- `auto` (default) — Chromium first; fall back to the plain layout **only**
  when no browser can start (missing executable, missing system libraries,
  or the `playwright` package absent). A frontend/print-page failure still
  returns 503, so a real outage is not hidden behind a plainer document.
- `chromium` — never fall back; missing Chromium is a 503.

Every PDF download response carries `X-Aurora-PDF-Renderer: chromium` or
`fallback`, so which layout a user got is never silent. The fallback
honours page size (A4/Letter), margins, section order/visibility, and
custom sections; template, spacing, font, photo, and link-style settings
apply only to the Chromium layout. Its text layer is real and
ATS-extractable. One limit: it uses the PDF base-14 Helvetica family
(WinAnsi), so CJK/Arabic/Devanagari text cannot be shown — common
punctuation is mapped (— → -, ₹ → Rs.) and other unsupported characters
are dropped. Use the Docker shape for those resumes.

Note the other Chromium consumers — page-fit measurement and the ATS
parse-check of the rendered resume — still need a browser and will error
on native Python; only the two download endpoints have the fallback.

## Option A: native Python (blueprint)

1. In Render: **New → Blueprint**, point it at this repo. `render.yaml`
   creates the `aurora-backend` web service from `apps/backend`.
2. Fill the prompted values (`sync: false` in `render.yaml`):
   - `ALLOWED_HOSTS` — **required, exact backend hostname**, e.g.
     `aurora-backend.onrender.com`. The host guard
     (`app/host_guard.py`) rejects any other `Host`, including Render's
     health check, so a wrong/missing value means the deploy never goes
     healthy. If Render assigns a suffixed hostname because the name was
     taken, update this to match. Do not use `*` on a public host.
   - `FRONTEND_BASE_URL` — the Vercel origin, no trailing slash.
   - `DATABASE_URL` — PostgreSQL connection string (e.g. Supabase).
     Without it the app uses SQLite in the service filesystem, which the
     free plan wipes on deploy/restart: resumes would not survive.
   - `AURORA_ACCESS_TOKEN` — same value as on Vercel
     (see `docs/production-gates.md`).
   - `LLM_MODEL`, `LLM_API_KEY` — provider settings (`LLM_PROVIDER`
     defaults to `openai` in the blueprint; change it if needed).
3. `PYTHON_VERSION` is pinned to `3.14.11` in the blueprint because
   `pyproject.toml` requires Python ≥ 3.14. If Render rejects that exact
   patch, set any available 3.14.x in the dashboard.
4. Deploy, then verify (below). `AURORA_UI_USER` / `AURORA_UI_PASSWORD`
   are **not** needed in fallback mode — they exist so Chromium can load
   gated print pages, and no browser runs here.

`requirements.txt` still installs the `playwright` Python package (no
browser binary is downloaded — that is a separate `playwright install`
step this deploy deliberately never runs). It is unused in fallback mode;
keeping one requirements file avoids a second list drifting out of sync.

## Option B: Docker service (template-exact PDFs)

1. In Render: **New → Web Service**, runtime **Docker**, Dockerfile path
   `Dockerfile.backend`, build context = repository root.
2. Set the same environment variables as above, except `PDF_RENDERER`
   (the image already sets `auto`) and `PYTHON_VERSION` (the image pins
   Python). Add `AURORA_UI_USER` / `AURORA_UI_PASSWORD` matching Vercel if
   the UI gate is on, so Chromium can load the print pages
   (`docs/production-gates.md`).
3. The container binds `$PORT` (Render injects it) and health-checks
   `/api/v1/health`.

Locally: `docker build -f Dockerfile.backend -t aurora-backend .`

## Verify after deploy

```bash
curl -i https://<backend-host>/api/v1/health          # 200
curl -i https://<backend-host>/api/v1/resumes         # 401 without token (gate on)
# With a resume id and the access token, check the renderer header:
curl -sI -H "X-Aurora-Access-Token: <token>" \
  "https://<backend-host>/api/v1/resumes/<id>/pdf" | grep -i x-aurora-pdf-renderer
# native Python -> fallback ; Docker -> chromium
```

Then download one resume PDF and one cover-letter PDF from the UI and
confirm the text is selectable (copy a line out of the PDF).
