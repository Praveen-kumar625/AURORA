# Praveen Kumar Jayswal
"""Health check and status endpoints."""

import asyncio
import logging

from fastapi import APIRouter

from app.chatgpt_auth import is_connected as chatgpt_is_connected
from app.config import settings
from app.database import db
from app.endpoint_policy import api_base_blocked
from app.llm import (
    AGENT_PROVIDER,
    LLMConfig,
    get_llm_config,
    get_request_llm_config,
    operation_timeout_seconds,
)
from app.schemas import HealthResponse, StatusResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])

# Returned for database_stats when the stats query itself fails, so /status can
# still respond (degraded) instead of 500-ing. "available": False tells clients
# the zeros are placeholders, not an empty database.
_EMPTY_DB_STATS = {
    "total_resumes": 0,
    "total_jobs": 0,
    "total_improvements": 0,
    "has_master_resume": False,
    "available": False,
}


def _request_timeout_seconds(config: LLMConfig | None) -> float:
    """The AI operation budget the web app should wait for, isolated like the rest.

    ``config`` is the one ``get_status`` already loaded; None when that failed
    (or a guest sent no BYOK headers), and the plain budget then applies.
    """
    if config is None and settings.aurora_guest_mode:
        return float(settings.request_timeout_seconds)
    try:
        return operation_timeout_seconds(config)
    except Exception:
        logger.exception("Status: request timeout lookup failed")
        return float(settings.request_timeout_seconds)


def _llm_configured(config: LLMConfig) -> bool:
    """Whether a usable model is configured, without contacting the provider.

    Mirrors the preconditions ``check_llm_health`` checks before its probe:
    a key (or a provider that runs without one / a ChatGPT sign-in), the key
    confirmed for the saved Base URL, and an endpoint the SSRF policy allows.
    """
    if not getattr(config, "endpoint_confirmed", True):
        return False
    if api_base_blocked(config.provider, getattr(config, "api_base", None)):
        return False
    return bool(
        config.api_key
        or config.provider in ("ollama", "openai_compatible", "claude_cli")
        or (config.provider == "chatgpt" and chatgpt_is_connected())
    )


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Lightweight liveness check for Docker HEALTHCHECK.

    Does NOT call the LLM provider.
    """
    return HealthResponse(status="healthy")


@router.get("/status", response_model=StatusResponse)
async def get_status() -> StatusResponse:
    """Get comprehensive application status, without calling the LLM.

    ``llm_healthy`` reports configuration state only (see
    ``_llm_configured``): this endpoint is polled by the web app, and a real
    completion per poll would spend the provider key and could be driven by
    anyone who can reach it. The explicit live probe is
    ``POST /config/llm-test``. Each subsystem check is isolated: a failure in
    the config load or the database stats query degrades only its own field
    instead of 500-ing the whole endpoint.
    """
    if settings.aurora_guest_mode:
        # Guest mode reads neither the stored config nor the database:
        # llm_configured reflects only the caller's BYOK headers, and the
        # database fields stay at their empty placeholders.
        config = get_request_llm_config()
        llm_configured = config is not None and await asyncio.to_thread(
            _llm_configured, config
        )
        return StatusResponse(
            status="ready" if llm_configured else "setup_required",
            llm_configured=llm_configured,
            agent_mode=False,
            llm_healthy=llm_configured,
            has_master_resume=False,
            database_stats=dict(_EMPTY_DB_STATS),
            guest_mode=True,
            request_timeout_seconds=_request_timeout_seconds(config),
        )

    llm_configured = False
    agent_mode = False
    config: LLMConfig | None = None
    try:
        config = get_llm_config()
        # In agent mode the user's coding agent does the AI work, so the app
        # has no model of its own to configure.
        agent_mode = config.provider == AGENT_PROVIDER
        # In a thread: the endpoint-policy check resolves the hostname in
        # hosted mode, and DNS must not stall the event loop.
        llm_configured = not agent_mode and await asyncio.to_thread(
            _llm_configured, config
        )
    except Exception:
        logger.exception("Status: LLM configuration check failed")

    db_stats: dict = dict(_EMPTY_DB_STATS)
    try:
        db_stats = await db.get_stats()
    except Exception:
        logger.exception("Status: database stats failed")

    has_master_resume = bool(db_stats.get("has_master_resume"))
    # No provider call is made here, so "healthy" means "configured and
    # allowed to be called"; see the docstring above.
    llm_healthy = llm_configured

    return StatusResponse(
        status="ready"
        if (llm_healthy or agent_mode) and has_master_resume
        else "setup_required",
        llm_configured=llm_configured,
        agent_mode=agent_mode,
        llm_healthy=llm_healthy,
        has_master_resume=has_master_resume,
        database_stats=db_stats,
        request_timeout_seconds=_request_timeout_seconds(config),
    )
