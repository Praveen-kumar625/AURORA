# Praveen Kumar Jayswal
"""SSRF policy for the LLM api_base (app/endpoint_policy.py)."""

from unittest.mock import AsyncMock

import pytest

from app import endpoint_policy
from app.config import settings
from app.endpoint_policy import EndpointBlockedError, validate_api_base
from app.llm import LLMConfig, _route_acompletion, check_llm_health

pytestmark = pytest.mark.unit


@pytest.fixture
def hosted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "aurora_hosted_mode", True)


@pytest.fixture
def fake_dns(monkeypatch: pytest.MonkeyPatch) -> dict[str, tuple[str, ...]]:
    """Resolve hostnames from a table instead of real DNS."""
    table: dict[str, tuple[str, ...]] = {}

    def resolve(host: str, port: int) -> tuple[str, ...]:
        if host not in table:
            raise EndpointBlockedError(f"unresolvable {host}")
        return table[host]

    monkeypatch.setattr(endpoint_policy, "_resolve_host", resolve)
    return table


class TestLocalMode:
    """Local/dev is the default: a local Ollama/LM Studio server is allowed."""

    @pytest.mark.parametrize(
        "provider,api_base",
        [
            ("ollama", None),
            ("ollama", "http://localhost:11434"),
            ("ollama", "http://host.docker.internal:11434"),
            ("openai_compatible", "http://192.168.1.20:1234/v1"),
            ("openai_compatible", "http://10.0.0.5:8080/v1"),
            ("openai", "https://api.openai.com/v1"),
            ("openai", None),
        ],
    )
    def test_private_endpoints_allowed(self, provider, api_base) -> None:
        validate_api_base(provider, api_base)

    def test_non_http_scheme_rejected_even_locally(self) -> None:
        with pytest.raises(EndpointBlockedError):
            validate_api_base("openai_compatible", "file:///etc/passwd")


class TestHostedMode:
    @pytest.mark.parametrize(
        "provider,api_base",
        [
            ("ollama", None),  # blank Ollama is LiteLLM's loopback default
            ("ollama", "http://localhost:11434"),
            ("ollama", "http://127.0.0.1:11434"),
            ("ollama", "http://[::1]:11434"),
            ("ollama", "http://host.docker.internal:11434"),
            ("openai_compatible", "http://10.0.0.5:8080/v1"),
            ("openai_compatible", "http://172.16.0.9/v1"),
            ("openai_compatible", "http://192.168.1.20:1234/v1"),
            ("openai_compatible", "http://100.64.0.1/v1"),  # CGNAT
            ("openai", "http://169.254.169.254/latest/meta-data/"),
            ("openai", "http://[fd00:ec2::254]/"),
            ("openai", "http://[::ffff:127.0.0.1]/v1"),  # mapped loopback
            ("openai", "http://[64:ff9b::a9fe:a9fe]/"),  # NAT64 metadata
            ("openai", "http://2130706433/v1"),  # 127.0.0.1 as one number
            ("openai", "http://0x7f000001/v1"),
            ("openai", "http://metadata.google.internal/"),
            ("openai", "http://metadata/"),
            ("openai", "http://ollama.internal:11434"),
            ("openai", "http://myserver:8080/v1"),  # single-label intranet name
            ("openai", "https://user:secret@8.8.8.8/v1"),  # embedded credentials
            ("openai", "gopher://8.8.8.8/"),
            ("openai", "not-a-url"),
        ],
    )
    def test_private_and_metadata_endpoints_blocked(
        self, hosted, provider, api_base
    ) -> None:
        with pytest.raises(EndpointBlockedError):
            validate_api_base(provider, api_base)

    @pytest.mark.parametrize(
        "provider,api_base",
        [
            ("openai", None),  # provider's own public endpoint
            ("openai", "https://8.8.8.8/v1"),
            ("ollama", "https://ollama.example.com"),
        ],
    )
    def test_public_endpoints_allowed(
        self, hosted, fake_dns, provider, api_base
    ) -> None:
        fake_dns["ollama.example.com"] = ("93.184.216.34",)
        validate_api_base(provider, api_base)

    def test_hostname_resolving_to_private_is_blocked(self, hosted, fake_dns) -> None:
        fake_dns["sneaky.example.com"] = ("93.184.216.34", "169.254.169.254")
        with pytest.raises(EndpointBlockedError):
            validate_api_base("openai", "https://sneaky.example.com/v1")

    def test_unresolvable_hostname_fails_closed(self, hosted, fake_dns) -> None:
        with pytest.raises(EndpointBlockedError):
            validate_api_base("openai", "https://missing.example.com/v1")

    def test_access_token_implies_hosted(self, monkeypatch) -> None:
        monkeypatch.setattr(settings, "aurora_access_token", "s3cret")
        with pytest.raises(EndpointBlockedError):
            validate_api_base("ollama", "http://localhost:11434")

    def test_explicit_operator_opt_in_allows_private_ollama(
        self, hosted, monkeypatch
    ) -> None:
        monkeypatch.setattr(settings, "aurora_allow_private_llm_endpoints", True)
        validate_api_base("ollama", "http://localhost:11434")

    @pytest.mark.parametrize("provider", ["chatgpt", "claude_cli", "agent"])
    def test_providers_ignoring_api_base_are_not_blocked(
        self, hosted, provider
    ) -> None:
        # Their requests never go to api_base (fixed URL / local binary / none).
        validate_api_base(provider, "http://169.254.169.254/")


class TestBlockedEndpointIsNeverCalled:
    async def test_route_refuses_before_transport(self, hosted) -> None:
        transport = AsyncMock()
        config = LLMConfig(
            provider="openai",
            model="m",
            api_key="sk-test",
            api_base="http://169.254.169.254/latest/meta-data/",
        )
        with pytest.raises(EndpointBlockedError):
            await _route_acompletion(config, transport, model="primary", messages=[])
        transport.acompletion.assert_not_awaited()

    async def test_health_probe_reports_blocked_without_calling(self, hosted) -> None:
        config = LLMConfig(
            provider="ollama", model="m", api_key="", api_base="http://localhost:11434"
        )
        result = await check_llm_health(config)
        assert result["healthy"] is False
        assert result["error_code"] == "endpoint_blocked"
