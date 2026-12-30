# Production access gates — setup guide

AURORA is a single-user app with no user accounts. On a public host, anyone
who finds the URL can open the app, read resumes, change the LLM
configuration, spend the saved provider key, or delete data. Two optional
gates close that hole. Both are off until you set them, so local development
is unchanged; turn both on for the public deployment (frontend on Vercel,
backend on Render).

| Gate | Variables | Where they are set | What it protects |
|---|---|---|---|
| UI gate (HTTP Basic auth) | `AURORA_UI_USER`, `AURORA_UI_PASSWORD` | Vercel (frontend) **and** Render (backend, same pair) | Every page and API call through the frontend |
| API gate (shared secret) | `AURORA_ACCESS_TOKEN` | Render (backend) **and** Vercel (frontend, same value) | Direct calls to the backend URL, bypassing the frontend |

How they fit together:

- `apps/frontend/proxy.ts` requires the Basic credentials for every page and
  API call when both UI variables are set on the frontend server.
- The backend (`apps/backend/app/access_guard.py`) rejects every `/api/v1`
  request without the token, except the `/api/v1/health` liveness probe,
  which stays open for platform health checks and returns no user data.
- The frontend's server-side API proxy (`apps/frontend/app/api/[...path]/route.ts`)
  injects the token from the frontend server's own environment, so the
  browser never sees it.
- The backend's PDF renderer loads print pages from the frontend and
  presents the UI credentials, which is why the same
  `AURORA_UI_USER` / `AURORA_UI_PASSWORD` pair must also exist on Render.
  Without it, PDF export breaks once the UI gate is on.

## The one rule: never `NEXT_PUBLIC_`

Never name any of these variables with a `NEXT_PUBLIC_` prefix, and never
copy their values into a `NEXT_PUBLIC_` variable. Next.js inlines
`NEXT_PUBLIC_` values into the JavaScript bundle sent to every visitor, so a
token or password stored that way is public the moment the site loads. The
existing `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_REQUEST_TIMEOUT_MS` are fine
because they are not secrets. `AURORA_ACCESS_TOKEN`, `AURORA_UI_USER`, and
`AURORA_UI_PASSWORD` must stay server-only, exactly as named above.

Also never commit real values to the repository or paste them into chat,
issues, or docs. `apps/backend/.env.example` shows the variable names only;
real values belong in the Render and Vercel dashboards.

## Step 1 — create the values

Generate a long random token locally, for example:

```bash
openssl rand -hex 32
```

Use that output as `AURORA_ACCESS_TOKEN`. Pick a strong, unique password for
`AURORA_UI_PASSWORD` (not reused from any other account) and a username for
`AURORA_UI_USER`. The username must not contain a colon; the password may
(the gate splits the credentials on the first colon only).

## Step 2 — set them on Render (backend)

In the Render dashboard, open the backend service, go to **Environment**,
and add:

```text
AURORA_ACCESS_TOKEN=<the generated token>
AURORA_UI_USER=<the chosen username>
AURORA_UI_PASSWORD=<the chosen password>
```

Save. Render restarts the service with the new environment. Also confirm
`FRONTEND_BASE_URL` there points at the real frontend origin.

## Step 3 — set them on Vercel (frontend)

In the Vercel dashboard, open the frontend project, go to
**Settings → Environment Variables**, and add for the **Production**
environment (add Preview too only if preview deployments should be gated,
ideally with different values):

```text
AURORA_ACCESS_TOKEN=<the same generated token as on Render>
AURORA_UI_USER=<the same username as on Render>
AURORA_UI_PASSWORD=<the same password as on Render>
```

Then redeploy the frontend. Environment variable changes do not apply to an
already-built deployment; the new values take effect only after a redeploy.
Also confirm `BACKEND_ORIGIN` there points at the Render backend origin.

Set both sides before relying on either: if the token is set on Render but
not yet on Vercel, the UI's API calls will fail with 401 until the frontend
redeploy finishes. Plan the two changes back to back.

## Footguns

- **Half-set UI gate is off.** If only one of `AURORA_UI_USER` /
  `AURORA_UI_PASSWORD` is set, the gate stays disabled and the site is
  open. Set both, everywhere they are needed.
- **Mismatched token = broken UI.** The token on Vercel must be byte-for-byte
  the token on Render. A typo shows up as 401 errors on every API call while
  pages still load.
- **Mismatched UI pair = broken PDF export.** If Render's
  `AURORA_UI_USER` / `AURORA_UI_PASSWORD` differ from Vercel's, the PDF
  renderer cannot load print pages.
- **This is a deployment gate, not user accounts.** Everyone with the
  password shares one workspace. Do not share the credentials publicly.

## Verify after setup

1. Open the frontend URL in a private/incognito window. The browser should
   ask for a username and password before showing anything. A wrong password
   is rejected (401); the correct pair loads the app.
2. Check the backend directly (replace the host with the real backend URL):

   ```bash
   curl -i https://<backend-host>/api/v1/health    # 200, stays open
   curl -i https://<backend-host>/api/v1/resumes   # 401 without the token
   ```

3. Use the app normally: load the dashboard, run one AI action, and export
   a PDF. All three should work, which proves the proxy token injection and
   the PDF renderer's credentials are correct.
4. View the page source / browser bundle and confirm the token and password
   do not appear anywhere in what the browser downloads.

## Rotating the secrets

If a value may have leaked, generate a new token (and/or password), update
it on both Render and Vercel, redeploy the frontend, and repeat the checks
above. The old value stops working as soon as both sides have restarted
with the new one.
