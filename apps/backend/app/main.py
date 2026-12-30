# Praveen Kumar Jayswal
"""FastAPI application entry point."""

import asyncio
import logging
import sys
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

# Fix for Windows: Use ProactorEventLoop for subprocess support (Playwright)
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

logger = logging.getLogger(__name__)
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.access_guard import AccessGuardMiddleware
from app.ai_budget import operation_error_content
from app.ai_limits import LLMRateLimitError
from app.config import settings
from app.database import DatabaseBusyError, db
from app.endpoint_policy import EndpointBlockedError
from app.guest_mode import GuestModeMiddleware
from app.host_guard import HostGuardMiddleware
from app.llm import GuestLLMConfigRequiredError, RequestLLMConfigError
from app.pdf import close_pdf_renderer
from app.routers import (
    applications_ai_router,
    applications_router,
    ats_router,
    chatgpt_callback_router,
    chatgpt_router,
    config_router,
    enrichment_router,
    guest_router,
    health_router,
    jobs_router,
    resume_wizard_router,
    resumes_router,
    writing_router,
)
from app.routers.resumes import drain_processing_cleanup_tasks


def _configure_application_logging() -> None:
    """Set application log level from configuration."""
    numeric_level = getattr(logging, settings.log_level, logging.INFO)
    logging.getLogger("app").setLevel(numeric_level)


_configure_application_logging()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifespan manager."""
    if settings.aurora_guest_mode:
        # Stateless public deployment: no database, no queue, no stored
        # keys to migrate. The guest endpoints need none of them.
        logger.info("Guest mode: stateless, database and queue not started")
        yield
        return
    # Startup
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if settings.database_url:
        from app.db_url import redact

        logger.info("Using PostgreSQL at %s", redact(settings.database_url))
    # Import a legacy TinyDB database into SQLite if present (idempotent).
    # Fail-fast on error: starting with an empty DB would look like data loss.
    from app.scripts.migrate_tinydb_to_sqlite import migrate as migrate_tinydb

    result = await migrate_tinydb()
    if result.get("status") == "migrated":
        logger.info("Startup data migration: %s", result)
    # Fold any legacy plaintext API keys into the encrypted store (idempotent,
    # non-clobbering), then strip them from config.json.
    from app.config_store import migrate_legacy_keys

    migrate_legacy_keys()

    from app.services.queue_worker import queue_manager

    await queue_manager.start()
    # PDF renderer uses lazy initialization - will initialize on first use
    yield
    await _shutdown()


async def _run_shutdown_step(step: Awaitable[object], error_message: str) -> None:
    """Run one shutdown step, logging a failure so the next step still runs."""
    try:
        await step
    except Exception:
        logger.exception(error_message)


async def _shutdown() -> None:
    """Release every resource, in order.

    Each step runs even if an earlier one fails or shutdown is cancelled; a
    cancellation still propagates once every step has run.
    """
    from app.services.queue_worker import queue_manager

    try:
        await _run_shutdown_step(
            queue_manager.stop(), "Error stopping the tailoring queue"
        )
    finally:
        try:
            await _run_shutdown_step(
                drain_processing_cleanup_tasks(), "Error draining processing cleanup"
            )
        finally:
            try:
                await _run_shutdown_step(
                    close_pdf_renderer(), "Error closing PDF renderer"
                )
            finally:
                await _run_shutdown_step(db.close(), "Error closing database")


app = FastAPI(
    title="AURORA API",
    description="AI-powered resume tailoring for job descriptions",
    version=__version__,
    lifespan=lifespan,
    # Hosted/guest mode: no public API docs/schema. (The guest middleware
    # also refuses them if the mode is flipped on after import.)
    docs_url=None
    if settings.aurora_access_token or settings.aurora_guest_mode
    else "/docs",
    redoc_url=None
    if settings.aurora_access_token or settings.aurora_guest_mode
    else "/redoc",
    openapi_url=None
    if settings.aurora_access_token or settings.aurora_guest_mode
    else "/openapi.json",
)


@app.exception_handler(DatabaseBusyError)
async def database_busy_handler(
    request: Request, error: DatabaseBusyError
) -> JSONResponse:
    logger.warning("Database write contention for %s", request.url.path, exc_info=error)
    return JSONResponse(
        status_code=503,
        content=operation_error_content(
            request, "Database is busy. Please retry shortly."
        ),
        headers={"Retry-After": "1"},
    )


@app.exception_handler(LLMRateLimitError)
async def llm_rate_limit_handler(
    request: Request, error: LLMRateLimitError
) -> JSONResponse:
    """429 for LLM calls refused by the rate/spend cap (non-AI-route paths)."""
    return JSONResponse(
        status_code=429,
        content=operation_error_content(request, str(error)),
        headers={"Retry-After": str(error.retry_after_seconds)},
    )


@app.exception_handler(GuestLLMConfigRequiredError)
async def guest_llm_required_handler(
    request: Request, error: GuestLLMConfigRequiredError
) -> JSONResponse:
    """422 when guest mode has no per-request BYOK headers to spend."""
    return JSONResponse(
        status_code=422,
        content={
            "detail": str(error),
            "code": GuestLLMConfigRequiredError.code,
        },
    )


@app.exception_handler(RequestLLMConfigError)
async def request_llm_config_handler(
    request: Request, error: RequestLLMConfigError
) -> JSONResponse:
    """422 for incomplete/invalid BYOK headers; names headers, never values."""
    return JSONResponse(
        status_code=422,
        content={
            "detail": str(error),
            "code": error.code,
            "fields": list(error.fields),
        },
    )


@app.exception_handler(EndpointBlockedError)
async def endpoint_blocked_handler(
    request: Request, error: EndpointBlockedError
) -> JSONResponse:
    """422 for LLM endpoints the SSRF policy refuses to contact."""
    return JSONResponse(
        status_code=422,
        content=operation_error_content(request, str(error)),
    )


# CORS middleware - origins configurable via CORS_ORIGINS env var.
# Wildcards are dropped: with credentials they would reflect any origin.
# No cookie auth exists, so credentials stay off.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in settings.effective_cors_origins if o != "*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Authorization",
        "X-Aurora-Access-Token",
        # Per-request BYOK headers (guest mode); values are never stored.
        "X-Aurora-LLM-Provider",
        "X-Aurora-LLM-Model",
        "X-Aurora-LLM-Api-Key",
        "X-Aurora-LLM-Api-Base",
        "X-Aurora-LLM-Reasoning-Effort",
    ],
)
# Guest-mode route block + BYOK header scoping. Added before the access and
# host guards so it runs inside them (host first, then access token, then
# guest/BYOK, then CORS): a blocked route still gets CORS headers, and an
# access token, when set, still gates the guest endpoints.
app.add_middleware(GuestModeMiddleware)
# Optional shared-secret gate; inert unless AURORA_ACCESS_TOKEN is set.
app.add_middleware(AccessGuardMiddleware, access_token=settings.aurora_access_token)
# Added last so it runs first: reject requests for hosts this app does not serve.
app.add_middleware(HostGuardMiddleware, allowed_hosts=settings.effective_allowed_hosts)

# Include routers
app.include_router(health_router, prefix="/api/v1")
app.include_router(config_router, prefix="/api/v1")
app.include_router(resumes_router, prefix="/api/v1")
app.include_router(jobs_router, prefix="/api/v1")
app.include_router(enrichment_router, prefix="/api/v1")
app.include_router(applications_router, prefix="/api/v1")
app.include_router(applications_ai_router, prefix="/api/v1")
app.include_router(resume_wizard_router, prefix="/api/v1")
app.include_router(ats_router, prefix="/api/v1")
app.include_router(guest_router, prefix="/api/v1")
app.include_router(chatgpt_router, prefix="/api/v1")
app.include_router(writing_router, prefix="/api/v1")
# OpenAI redirects to 127.0.0.1:<port>/auth/callback; the path is fixed.
app.include_router(chatgpt_callback_router)


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "name": "AURORA API",
        "version": __version__,
        "docs": None
        if settings.aurora_access_token or settings.aurora_guest_mode
        else "/docs",
        "guest_mode": settings.aurora_guest_mode,
    }


def main():
    """Entry point for the project.scripts console script."""
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
    )


if __name__ == "__main__":
    main()
