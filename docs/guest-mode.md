# AURORA public guest mode

Public deployment runs with `AURORA_GUEST_MODE=1` (see `render.yaml`).

- BYOK: visitor saves provider/model/key in Settings; it is stored only in
  their browser localStorage and sent per-request in
  `x-aurora-llm-provider/model/api-key/api-base` headers. The server holds
  it in a request-scoped ContextVar, never writes it to config/DB/logs,
  and never falls back to an operator key.
- Resumes and tailored versions live in the visitor browser
  (`aurora:guest:v1`), with export/import. `/guest` is the public flow:
  parse upload/paste, tailor, ATS score, PDF download.
- Stateless endpoints: `POST /api/v1/guest/parse-resume|tailor|ats|pdf|llm-test`.
  Uploads capped at 5MB; SSRF endpoint policy and LLM rate/spend caps apply.
- Shared DB-backed routes return 403 `guest_mode_restricted` in guest mode,
  so one visitor can never read another visitor's data. Lifespan skips
  DB/queue/key migration; no DATABASE_URL or LLM_API_KEY is required.
- Subscription/agent providers (ChatGPT plan, Claude CLI, agent) are refused
  per-request because they would spend an operator plan.
- Known limits: guest tailor is the core pipeline (no writing loop,
  cover-letter, page-fit or server persistence); PDF is the plain
  selectable-text fallback layout on Render native Python; browser storage
  is ~5MB localStorage with export for backup.
