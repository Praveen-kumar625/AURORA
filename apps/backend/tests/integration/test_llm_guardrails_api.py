# Praveen Kumar Jayswal
"""Hosted-mode SSRF guardrails on the config endpoints."""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app


@pytest.fixture
def client():
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
def hosted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "aurora_hosted_mode", True)


async def test_save_private_api_base_rejected_in_hosted_mode(client, hosted) -> None:
    async with client:
        resp = await client.put(
            "/api/v1/config/llm-api-key",
            json={
                "provider": "ollama",
                "model": "llama3",
                "api_base": "http://169.254.169.254/latest/meta-data/",
            },
        )
        assert resp.status_code == 422
        assert resp.json()["detail"]["code"] == "endpoint_blocked"
        # Nothing was saved.
        saved = await client.get("/api/v1/config/llm-api-key")
        assert saved.json()["api_base"] != "http://169.254.169.254/latest/meta-data/"


async def test_save_local_ollama_allowed_in_local_mode(client) -> None:
    with patch("app.routers.config.check_llm_health", new_callable=AsyncMock) as probe:
        probe.return_value = {"healthy": True}
        async with client:
            resp = await client.put(
                "/api/v1/config/llm-api-key",
                json={
                    "provider": "ollama",
                    "model": "llama3",
                    "api_base": "http://localhost:11434",
                },
            )
    assert resp.status_code == 200
    assert resp.json()["api_base"] == "http://localhost:11434"


async def test_llm_test_private_endpoint_blocked_in_hosted_mode(client, hosted) -> None:
    """The live probe must not contact a metadata address in hosted mode.

    The suite blocks real sockets, so a probe that tried to connect would
    surface as a generic health_check_failed instead of endpoint_blocked.
    """
    async with client:
        resp = await client.post(
            "/api/v1/config/llm-test",
            json={
                "provider": "openai",
                "model": "m",
                "api_key": "sk-test",
                "api_base": "http://169.254.169.254/latest/meta-data/",
            },
        )
    assert resp.status_code == 200
    assert resp.json()["healthy"] is False
    assert resp.json()["error_code"] == "endpoint_blocked"
