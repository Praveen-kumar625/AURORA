# CI workflow — current blocker

Status checked locally on 30 December 2026 against the working tree in this
repository. Nothing here was pushed; this note records what blocks a green CI
run so the owner of each file can clear it.

## What CI runs

`.github/workflows/ci.yml` triggers on pushes to `main` and on pull requests,
with read-only repository permissions (`contents: read`). It needs no secrets
as written. Three jobs:

| Job | Working directory | Steps |
|---|---|---|
| `backend` | `apps/backend` | `uv sync --extra dev`, `uv run ruff check`, `uv run pytest -q -n 4 --dist loadgroup -p no:cacheprovider` (Python 3.14) |
| `frontend` | `apps/frontend` | `npm ci`, `npm run typecheck`, `npm run lint`, `npm test`, `npm run build` (Node 26.15.1) |
| `locales` | repository root | `python3 scripts/check_locale_parity.py` (Python 3.12) |

The version pins are consistent with the project files: Node `26.15.1` matches
`engines` in `apps/frontend/package.json`, and Python 3.14 matches
`requires-python = ">=3.14"` in `apps/backend/pyproject.toml`.

## The blocker: frontend format check

`npm run lint` in `apps/frontend` is `oxlint` followed by
`oxfmt --check "**/*.{js,jsx,mjs,cjs,ts,tsx,mts,cts}"`. The lint half passes
(0 warnings, 0 errors on 550 files). The format half fails:

```text
$ ./node_modules/.bin/oxfmt --check "**/*.{js,jsx,mjs,cjs,ts,tsx,mts,cts}"
Checking formatting...

tests/page-breaks.test.ts (0ms)
tests/section-helpers.test.ts (0ms)

Format issues found in above 2 files. Run without `--check` to fix.
Finished in 191ms on 551 files using 4 threads.
(exit code 1)
```

Because `lint` runs before `npm test` and `npm run build` in the `frontend`
job, CI stops there and never reaches the test or build steps.

The two files are in different states:

- `apps/frontend/tests/section-helpers.test.ts` is committed and unmodified,
  so this failure exists on the committed tree, not only locally.
- `apps/frontend/tests/page-breaks.test.ts` has uncommitted pagination work.
  It was deliberately not touched by the docs/misc pass that wrote this note;
  whoever owns the pagination change should format it as part of that change.

A third file, `apps/frontend/components/home/hero.tsx`, also failed the check
and has already been formatted in the working tree (formatting only, the
uncommitted hero redesign is unchanged). It no longer appears in the list
above.

## How to clear it

From `apps/frontend`, format only the two files, then re-run the exact CI
step:

```bash
./node_modules/.bin/oxfmt tests/page-breaks.test.ts tests/section-helpers.test.ts
npm run lint
```

Prefer the targeted command over `npm run format` (which runs `oxfmt` over
the whole frontend tree) so unrelated files are not rewritten in the same
change. Formatting is whitespace/line-break only; review the diff before
committing, as with any change.

## Verified and not verified

Verified locally on 30 December 2026:

- `oxlint` over the frontend: pass (0 warnings, 0 errors, 550 files).
- `oxfmt --check` over the frontend: fail, exactly the two files above.
- `python3 scripts/check_locale_parity.py`: pass
  (`locale-parity: ok all locale files match en.json`).

Not run in this docs-only pass, so not claimed either way: backend
`ruff check` and `pytest`, frontend `typecheck`, `npm test`, and
`npm run build`. CI also only sees committed code — uncommitted changes in
this working tree (including the hero formatting fix) are not checked until
they are committed and pushed or opened as a pull request.
