# Praveen Kumar Jayswal
"""Public guest mode gate and per-request BYOK header handling.

Two jobs, both at the ASGI edge so they cover every route:

* **BYOK headers** (always on): ``x-aurora-llm-provider`` / ``-model`` /
  ``-api-key`` / ``-api-base`` (plus optional ``-reasoning-effort``) are
  parsed into an ``LLMConfig`` held only in a context variable for the life
  of the request (see ``app.llm``). The key is never stored, cached, or
  logged. An incomplete/invalid set is recorded, not refused here — a
  browser may send a half-configured provider on every call, and routes
  that call no model (status, guest PDF/ATS) must still answer — but the
  first code that needs a model surfaces it as a 422 naming headers, never
  values, instead of falling back to the operator's key. Parsing here,
  rather than with FastAPI header parameters, keeps the key out of
  FastAPI's validation-error echo.
* **Guest mode** (``AURORA_GUEST_MODE=1``): only ``/``, health, status and
  the stateless ``/api/v1/guest`` endpoints answer. Every DB-backed or
  shared route — resumes, jobs, applications, config, ChatGPT sign-in, the
  API docs — is refused with 403 before any handler, database, or stored
  key is touched.

The access-token gate (``app/access_guard.py``) still applies when the
operator sets one; guest mode does not bypass it. Settings are read per
request so tests (and only tests) can flip the mode on a live app.
"""

import logging

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings
from app.llm import (
    RequestLLMConfigError,
    request_llm_config_from_headers,
    reset_request_llm_config,
    reset_request_llm_config_error,
    set_request_llm_config,
    set_request_llm_config_error,
)

logger = logging.getLogger(__name__)

#: Exact paths a guest may reach, besides the guest prefix below. ``/`` is
#: the name/version probe; it carries no user data.
GUEST_ALLOWED_PATHS = frozenset({"/", "/api/v1/health", "/api/v1/status"})
GUEST_PATH_PREFIX = "/api/v1/guest"


def guest_mode_enabled() -> bool:
    """Whether public guest mode is on for this request."""
    return bool(settings.aurora_guest_mode)


def guest_path_allowed(path: str) -> bool:
    """Whether ``path`` may answer in guest mode."""
    return (
        path in GUEST_ALLOWED_PATHS
        or path == GUEST_PATH_PREFIX
        or path.startswith(GUEST_PATH_PREFIX + "/")
    )


class GuestModeMiddleware:
    """Refuse shared routes in guest mode; scope BYOK headers to a request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if guest_mode_enabled() and not guest_path_allowed(path):
            logger.warning("Refused non-guest route in guest mode: %s", path)
            await JSONResponse(
                {
                    "detail": (
                        "This deployment runs in guest mode. Only the "
                        "stateless /api/v1/guest endpoints are available."
                    ),
                    "code": "guest_mode_restricted",
                },
                status_code=403,
            )(scope, receive, send)
            return
        config = None
        error: RequestLLMConfigError | None = None
        try:
            config = request_llm_config_from_headers(Headers(scope=scope))
        except RequestLLMConfigError as caught:
            # Deferred: non-LLM routes still answer; get_llm_config (and
            # the guest LLM endpoints) surface this as a 422. Header names
            # only; the values (the key above all) never leave.
            error = caught
        token = set_request_llm_config(config)
        error_token = set_request_llm_config_error(error)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_request_llm_config_error(error_token)
            reset_request_llm_config(token)
