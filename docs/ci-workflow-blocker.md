# CI workflow — current status

Checked 30 December 2026.

## Formatting: fixed

The frontend format blocker is cleared. Targeted `oxfmt` was run on
`tests/home-hero.test.tsx`, `tests/swiss-guard.test.ts`,
`tests/page-breaks.test.ts`, `tests/section-helpers.test.ts`, and
`components/home/hero.tsx`. After that:

- `npm run lint` passes: oxlint 0 warnings / 0 errors (550 files), and
  `oxfmt --check` is clean (551 files).
- Targeted frontend tests pass (hero, Swiss guard, page-breaks,
  section-helpers).
- Backend `ruff check` and `ruff format --check` pass on the PDF/ATS files
  changed in the same pass.

## Remaining blocker: workflow file cannot be pushed by the GitHub App

`.github/workflows/ci.yml` exists locally (backend ruff+pytest on Python
3.14, frontend typecheck+lint+test+build on Node 26.15.1, locale parity;
read-only `contents: read`, no secrets needed), but it is **not on remote
`main`**: the Muse GitHub App lacks workflow-write permission and GitHub
returns `403 Resource not accessible by integration` for workflow files.
Until the repository owner pushes that one file (or grants the App workflow
permission), no GitHub Actions CI run exists, so CI is not green — it has
not run at all. Local checks above are the evidence available meanwhile.

## Owner action

Push `.github/workflows/ci.yml` from a local clone with normal GitHub
credentials, then confirm the first Actions run. If the frontend build step
fails on Google Fonts fetching in CI, that is a network/font issue to fix
separately; it was not verified in the local VM.
