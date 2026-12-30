# Praveen Kumar Jayswal
"""Integration tests for health and status endpoints."""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.llm import LLMConfig
from app.main import app


@pytest.fixture
def client():
    """Async HTTP client for testing FastAPI endpoints."""
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


def _config(provider="openai", api_key="sk-test", api_base=None):
    return LLMConfig(provider=provider, model="m", api_key=api_key, api_base=api_base)


def _db_stats(has_master_resume=True, total_resumes=1):
    return {
        "total_resumes": total_resumes,
        "total_jobs": 0,
        "total_improvements": 0,
        "has_master_resume": has_master_resume,
    }


class TestHealthEndpoint:
    """GET /api/v1/health — lightweight liveness probe (does NOT call the LLM)."""

    async def test_health_returns_healthy(self, client):
        async with client:
            resp = await client.get("/api/v1/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "healthy"


class TestStatusEndpoint:
    """GET /api/v1/status — configuration state only, never a provider call."""

    @patch("app.routers.health.db", new_callable=AsyncMock)
    @patch("app.routers.health.get_llm_config")
    async def test_status_ready(self, mock_config, mock_db, client):
        mock_config.return_value = _config()
        mock_db.get_stats.return_value = _db_stats()
        async with client:
            resp = await client.get("/api/v1/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ready"
        assert data["llm_configured"] is True
        assert data["llm_healthy"] is True
        assert data["has_master_resume"] is True

    @patch("app.llm._route_acompletion", new_callable=AsyncMock)
    @patch("app.llm.check_llm_health", new_callable=AsyncMock)
    @patch("app.routers.health.db", new_callable=AsyncMock)
    @patch("app.routers.health.get_llm_config")
    async def test_status_never_calls_the_llm(
        self, mock_config, mock_db, mock_probe, mock_route, client
    ):
        """Polling /status must not spend the provider key: no health probe,
        no completion, however often it is called."""
        mock_config.return_value = _config()
        mock_db.get_stats.return_value = _db_stats()
        async with client:
            for _ in range(3):
                resp = await client.get("/api/v1/status")
                assert resp.status_code == 200
        mock_probe.assert_not_awaited()
        mock_route.assert_not_awaited()

    @patch("app.routers.health.db", new_callable=AsyncMock)
    @patch("app.routers.health.get_llm_config")
    async def test_status_setup_required(self, mock_config, mock_db, client):
        mock_config.return_value = _config(api_key="")
        mock_db.get_stats.return_value = _db_stats(
            has_master_resume=False, total_resumes=0
        )
        async with client:
            resp = await client.get("/api/v1/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "setup_required"
        assert data["llm_configured"] is False
        assert data["llm_healthy"] is False

    @patch("app.routers.health.db", new_callable=AsyncMock)
    @patch("app.routers.health.get_llm_config", side_effect=RuntimeError("config boom"))
    async def test_status_degrades_when_config_load_fails(
        self, _mock_config, mock_db, client
    ):
        """A failing config load degrades the LLM fields, not the endpoint."""
        mock_db.get_stats.return_value = _db_stats(total_resumes=2)
        async with client:
            resp = await client.get("/api/v1/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["llm_healthy"] is False
        assert data["has_master_resume"] is True
        assert data["database_stats"]["total_resumes"] == 2

    @patch("app.routers.health.db", new_callable=AsyncMock)
    @patch("app.routers.health.get_llm_config")
    async def test_status_degrades_when_db_stats_fails(
        self, mock_config, mock_db, client
    ):
        mock_config.return_value = _config()
        mock_db.get_stats.side_effect = RuntimeError("db boom")
        async with client:
            resp = await client.get("/api/v1/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["llm_healthy"] is True
        assert data["has_master_resume"] is False
        assert data["database_stats"]["total_resumes"] == 0
        assert data["database_stats"]["available"] is False

    @pytest.mark.parametrize("provider", ["openai_compatible", "ollama", "claude_cli"])
    @patch("app.routers.health.db", new_callable=AsyncMock)
    @patch("app.routers.health.get_llm_config")
    async def test_status_keyless_providers_are_configured_without_key(
        self, mock_config, mock_db, client, provider
    ):
        mock_config.return_value = _config(provider=provider, api_key="")
        mock_db.get_stats.return_value = _db_stats()
        async with client:
            resp = await client.get("/api/v1/status")
        assert resp.status_code == 200
        assert resp.json()["llm_configured"] is True
        assert resp.json()["status"] == "ready"

    @patch("app.routers.health.db", new_callable=AsyncMock)
    @patch("app.routers.health.get_llm_config")
    async def test_status_hosted_private_endpoint_is_not_configured(
        self, mock_config, mock_db, client, monkeypatch
    ):
        """A local Ollama endpoint saved before hosted mode reads as offline."""
        monkeypatch.setattr(settings, "aurora_hosted_mode", True)
        mock_config.return_value = _config(
            provider="ollama", api_key="", api_base="http://localhost:11434"
        )
        mock_db.get_stats.return_value = _db_stats()
        async with client:
            resp = await client.get("/api/v1/status")
        assert resp.status_code == 200
        assert resp.json()["llm_configured"] is False
        assert resp.json()["llm_healthy"] is False
        assert resp.json()["status"] == "setup_required"

    @pytest.mark.parametrize(
        "provider,api_base,expected",
        [
            ("openai", None, 240),
            ("ollama", None, 300),
            ("openai_compatible", "http://localhost:1234/v1", 300),
        ],
    )
    @patch("app.routers.health.db", new_callable=AsyncMock)
    async def test_status_reports_the_request_timeout_for_the_model(
        self, mock_db, client, provider, api_base, expected
    ):
        """The web app waits as long as the server does: a local model's longer
        budget reaches it here, with no frontend setting to keep in step."""
        config = _config(provider=provider, api_key="", api_base=api_base)
        mock_db.get_stats.return_value = {"has_master_resume": True}
        with (
            patch("app.routers.health.get_llm_config", return_value=config),
            patch("app.llm.get_llm_config", return_value=config),
        ):
            async with client:
                resp = await client.get("/api/v1/status")
        assert resp.status_code == 200
        assert resp.json()["request_timeout_seconds"] == expected

    @patch("app.routers.health.db", new_callable=AsyncMock)
    @patch("app.routers.health.get_llm_config", side_effect=RuntimeError("config boom"))
    @patch("app.llm.get_llm_config", side_effect=RuntimeError("config boom"))
    async def test_status_request_timeout_survives_a_config_failure(
        self, _mock_llm_config, _mock_config, mock_db, client
    ):
        mock_db.get_stats.return_value = {"has_master_resume": True}
        async with client:
            resp = await client.get("/api/v1/status")
        assert resp.status_code == 200
        assert resp.json()["request_timeout_seconds"] == 240
