# Praveen Kumar Jayswal
"""LLM rate limiting and daily spend cap (app/ai_limits.py)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.ai_limits import (
    LLMRateLimitError,
    estimate_call_tokens,
    reserve_llm_call,
)
from app.config import settings
from app.llm import LLMConfig, _route_acompletion, check_llm_health

pytestmark = pytest.mark.unit


def _set_limits(monkeypatch, *, per_minute=0, daily_calls=0, daily_tokens=0) -> None:
    monkeypatch.setattr(settings, "llm_rate_limit_per_minute", per_minute)
    monkeypatch.setattr(settings, "llm_daily_call_limit", daily_calls)
    monkeypatch.setattr(settings, "llm_daily_token_limit", daily_tokens)


class TestReserveLlmCall:
    def test_rate_limit_refuses_burst(self, monkeypatch) -> None:
        _set_limits(monkeypatch, per_minute=3)
        for _ in range(3):
            reserve_llm_call(10)
        with pytest.raises(LLMRateLimitError) as caught:
            reserve_llm_call(10)
        assert caught.value.code == "rate_limited"
        assert 1 <= caught.value.retry_after_seconds <= 60

    def test_daily_call_cap(self, monkeypatch) -> None:
        _set_limits(monkeypatch, daily_calls=2)
        reserve_llm_call(10)
        reserve_llm_call(10)
        with pytest.raises(LLMRateLimitError) as caught:
            reserve_llm_call(10)
        assert caught.value.code == "spend_cap_exceeded"
        assert caught.value.retry_after_seconds > 60

    def test_daily_token_cap_counts_estimates(self, monkeypatch) -> None:
        _set_limits(monkeypatch, daily_tokens=1000)
        reserve_llm_call(600)
        with pytest.raises(LLMRateLimitError) as caught:
            reserve_llm_call(600)
        assert caught.value.code == "spend_cap_exceeded"

    def test_single_call_over_token_cap_refused(self, monkeypatch) -> None:
        _set_limits(monkeypatch, daily_tokens=100)
        with pytest.raises(LLMRateLimitError):
            reserve_llm_call(101)

    def test_zero_disables_each_limit(self, monkeypatch) -> None:
        _set_limits(monkeypatch)
        for _ in range(50):
            reserve_llm_call(10**9)

    def test_refused_call_reserves_nothing(self, monkeypatch) -> None:
        _set_limits(monkeypatch, per_minute=1, daily_calls=10)
        reserve_llm_call(10)
        with pytest.raises(LLMRateLimitError):
            reserve_llm_call(10)
        # The refusal did not consume the daily budget: raising the rate
        # limit lets the remaining daily calls through.
        monkeypatch.setattr(settings, "llm_rate_limit_per_minute", 100)
        for _ in range(9):
            reserve_llm_call(10)


class TestEstimateCallTokens:
    def test_prompt_plus_output_cap(self) -> None:
        messages = [{"role": "user", "content": "x" * 400}]
        assert estimate_call_tokens(messages, {"max_tokens": 64}) == 164

    def test_list_content_and_default_output_cap(self) -> None:
        messages = [{"role": "user", "content": [{"type": "text", "text": "x" * 40}]}]
        assert estimate_call_tokens(messages, {}) == 10 + 4096


def _ok_response():
    message = SimpleNamespace(content="ok", reasoning_content=None, thinking=None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="stop")],
        model="m",
    )


class TestRouteEnforcement:
    async def test_call_over_rate_limit_never_reaches_transport(
        self, monkeypatch
    ) -> None:
        _set_limits(monkeypatch, per_minute=1)
        transport = AsyncMock()
        transport.acompletion = AsyncMock(return_value=_ok_response())
        config = LLMConfig(provider="openai", model="m", api_key="sk-test")
        kwargs = {"model": "primary", "messages": [{"role": "user", "content": "hi"}]}
        await _route_acompletion(config, transport, **kwargs)
        with pytest.raises(LLMRateLimitError):
            await _route_acompletion(config, transport, **kwargs)
        assert transport.acompletion.await_count == 1

    async def test_health_probe_reports_rate_limit(self, monkeypatch) -> None:
        _set_limits(monkeypatch, per_minute=1)
        reserve_llm_call(10)  # the minute's only slot is gone
        config = LLMConfig(provider="openai", model="m", api_key="sk-test")
        result = await check_llm_health(config)
        assert result["healthy"] is False
        assert result["error_code"] == "rate_limited"
        assert result["retry_after_seconds"] >= 1
