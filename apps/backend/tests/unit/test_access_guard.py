# Praveen Kumar Jayswal
"""The optional AURORA_ACCESS_TOKEN gate (app/access_guard.py)."""

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from app.access_guard import AccessGuardMiddleware

pytestmark = pytest.mark.unit


async def _ok(request):
    return JSONResponse({"ok": True})


def _client(token: str) -> AsyncClient:
    app = Starlette(
        routes=[
            Route("/api/v1/health", _ok),
            Route("/api/v1/resumes", _ok, methods=["GET", "DELETE"]),
            Route("/", _ok),
        ]
    )
    app.add_middleware(AccessGuardMiddleware, access_token=token)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_unset_token_leaves_api_open() -> None:
    async with _client("") as client:
        assert (await client.get("/api/v1/resumes")).status_code == 200


async def test_set_token_rejects_missing_and_wrong_tokens() -> None:
    async with _client("s3cret-token") as client:
        assert (await client.get("/api/v1/resumes")).status_code == 401
        wrong = await client.get(
            "/api/v1/resumes", headers={"X-Aurora-Access-Token": "nope"}
        )
        assert wrong.status_code == 401
        assert (await client.delete("/api/v1/resumes")).status_code == 401


async def test_set_token_accepts_header_and_bearer() -> None:
    async with _client("s3cret-token") as client:
        by_header = await client.get(
            "/api/v1/resumes", headers={"X-Aurora-Access-Token": "s3cret-token"}
        )
        assert by_header.status_code == 200
        by_bearer = await client.get(
            "/api/v1/resumes", headers={"Authorization": "Bearer s3cret-token"}
        )
        assert by_bearer.status_code == 200


async def test_health_and_root_stay_open() -> None:
    async with _client("s3cret-token") as client:
        assert (await client.get("/api/v1/health")).status_code == 200
        assert (await client.get("/")).status_code == 200
