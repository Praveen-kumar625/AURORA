# Praveen Kumar Jayswal
"""Optional shared-secret gate for the API (single-user deployments).

AURORA has no user accounts: it is a single-user app. On a public host that
means anyone who finds the backend URL can read resumes, change the LLM
configuration, spend the saved provider key, or delete data. Setting
``AURORA_ACCESS_TOKEN`` closes that hole: every ``/api/v1`` request except the
liveness probe must present the token, either as ``X-Aurora-Access-Token`` or
as a Bearer token. The frontend server injects it from its own environment
(see the Next.js API proxy), so the token never reaches the browser.

Unset (the default) the gate is off and behaviour is unchanged, which keeps
local development and existing deployments working until the operator opts in.
This is a deployment gate, not multi-user authentication.
"""

import hmac
import logging

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

TOKEN_HEADER = "x-aurora-access-token"
# Liveness must stay open for platform health checks; it returns no user data.
OPEN_PATHS = frozenset({"/api/v1/health"})


def _presented_token(headers: Headers) -> str:
    token = headers.get(TOKEN_HEADER, "")
    if token:
        return token
    authorization = headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


class AccessGuardMiddleware:
    """Return 401 for API requests without the configured access token."""

    def __init__(self, app: ASGIApp, access_token: str) -> None:
        self.app = app
        self.access_token = access_token.strip()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        # Body-size cap always on: uploads are bounded at 4-5 MB in the
        # routers, so anything far larger is abuse, token or not.
        content_length = Headers(scope=scope).get("content-length", "")
        if content_length.isdigit() and int(content_length) > 12 * 1024 * 1024:
            await JSONResponse(
                {"detail": "Request body too large."}, status_code=413
            )(scope, receive, send)
            return
        if not self.access_token:
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if not path.startswith("/api/v1") or path in OPEN_PATHS:
            await self.app(scope, receive, send)
            return
        presented = _presented_token(Headers(scope=scope))
        if presented and hmac.compare_digest(presented, self.access_token):
            await self.app(scope, receive, send)
            return
        logger.warning("Rejected unauthenticated API request for %s", path)
        await JSONResponse(
            {"detail": "Missing or invalid access token."}, status_code=401
        )(scope, receive, send)
