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

## Alternatives checked (30 December 2026, no push made)

Exact copy prepared for the owner: `docs/ci.yml.to-push`
(byte-identical to `.github/workflows/ci.yml`,
sha256 `056718c23e218dacf3d867f62723d7e78c1e97f6b531511bde095c1349b80fad`).
Local `main` is 4 commits ahead of `origin/main` (`c8607e0` added the
workflow) plus a large uncommitted worktree, so pushing only the workflow
via the web UI runs CI against remote `main` code, not the local worktree.

1. **GitHub web UI (recommended, smallest):** owner creates the file in the
   browser while signed in as himself. No token, no local clone. See steps
   below.
2. **Owner local git push:** clone/pull, copy `docs/ci.yml.to-push` to
   `.github/workflows/ci.yml`, commit, `git push` with his own credentials.
   If he uses a classic PAT it needs the separate `workflow` scope; a
   fine-grained PAT needs Workflows read/write. Never paste a token in chat.
   This also pushes any other commits in that clone — check `git log
   origin/main..HEAD` first so the 4 local commits are not pushed by accident
   or, if wanted, are pushed knowingly.
3. **Grant the Muse GitHub App workflow permission:** not in the owner's
   gift from the connector docs — "GitHub App user tokens have no OAuth
   scopes to upgrade. Repository selection and Muse's separate read and
   write controls decide access." (`/opt/hatch/connectors/github/CONNECTOR.md`)
   App repository permissions are set by the App developer and re-approved
   on installation; reinstalling/re-selecting repositories does not add a
   Workflows permission the App does not request. Do not disconnect/re-OAuth
   for this.
4. **Store-as-docs then rename:** the App can push non-workflow paths, so
   `docs/ci.yml.to-push` can reach remote, but the final rename into
   `.github/workflows/ci.yml` still needs the owner in the web UI (step 1).
   It does not remove the owner step, it only moves the content.
5. **External CI (e.g. another hosted CI / Vercel-Render build checks):**
   config lives outside `.github/workflows/`, so it is pushable, but it is a
   new service/account, different runners/secrets, and not GitHub Actions
   green. Only worth it if Actions is abandoned.

No alternative makes CI green without a first real Actions run.

## Owner steps — web UI (about 2 minutes)

1. Open https://github.com/Praveen-kumar625/AURORA signed in as yourself.
2. **Add file → Create new file.**
3. In the name box type exactly `.github/workflows/ci.yml`
   (typing each `/` creates the folder).
4. Paste the full contents of `docs/ci.yml.to-push` (identical to the local
   `.github/workflows/ci.yml`). Do not retype — spaces matter in YAML.
5. **Commit changes…** → message `Add CI workflow` → commit directly to
   `main` (or a branch + PR if you want review first; the `pull_request`
   trigger then runs it on the PR).
6. Open the **Actions** tab → workflow **CI** → watch the three jobs:
   `backend`, `frontend`, `locales`. Green only counts when that run is green.
7. If `frontend` fails on Google Fonts fetching during `npm run build`,
   that is the known unverified risk noted above — send the run link/log,
   do not delete the build step to force green.

## Commands referenced — verified to exist locally (30 Dec 2026)

- Backend (`apps/backend/pyproject.toml`): `requires-python >=3.14`,
  `.python-version` `3.14`; dev extra has `ruff==0.17.8`, `pytest==9.2.0`,
  `pytest-xdist==3.9.0` (provides `-n` / `--dist loadgroup`), so
  `uv sync --extra dev`, `uv run ruff check`,
  `uv run pytest -q -n 4 --dist loadgroup -p no:cacheprovider` all resolve.
  Local venv: Python 3.14.11, ruff 0.17.8 check passed, pytest collected
  2754/2756 tests (2 deselected). `uv` itself is not installed in this VM,
  so `uv sync` was not run here; `setup-uv` provides it in CI.
- Frontend (`apps/frontend/package.json`, engines node `26.15.1`):
  `typecheck`=`tsc --noEmit`, `lint`=`oxlint && oxfmt --check ...`,
  `test`=`vitest run`, `build`=`next build` — all present, binaries in
  `node_modules/.bin`, `package-lock.json` present for `npm ci`/cache.
  Locally `npm run lint` and `npm run typecheck` passed (Node v24 here;
  26.15.1 is a real Node release, 17 Dec 2026). Full `npm test` /
  `npm run build` were not re-run in this check.
- Locales: `scripts/check_locale_parity.py` exists (pure stdlib) and passed:
  `locale-parity: ok all locale files match en.json`.
