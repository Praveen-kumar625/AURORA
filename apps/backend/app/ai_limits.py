# Praveen Kumar Jayswal
"""Explicit source and request limits; oversized input is rejected, not cut.

Also the LLM rate/spend guardrails: every provider call reserves a slot here
before it is made (``app.llm._route_acompletion`` is the choke point), so a
runaway loop or an abusive caller cannot spend the saved provider key without
bound. The counters are per process — with several workers/replicas each one
enforces the full limit, so the effective ceiling multiplies, and a restart
resets them; a shared store would be needed for an exact global cap. One
reservation is one routed call: the LiteLLM Router's own transport retries
(429/5xx/timeout) can turn it into a few provider attempts, so the caps are
ceilings with that much slack, not exact billing limits.
"""

import json
import logging
import math
import threading
import time
from collections import deque
from typing import Any

from fastapi import HTTPException

from app.config import settings

logger = logging.getLogger(__name__)

MAX_SOURCE_CHARACTERS = 200_000
MAX_JOB_CHARACTERS = 100_000
MAX_PROMPT_CHARACTERS = 512_000
MAX_ITEM_WORKERS = 4


class PromptSizeError(ValueError):
    """A rendered provider prompt exceeds the supported request size."""


def validate_prompt_size(value: str) -> None:
    """Reject a rendered prompt with a client-actionable exception type."""
    if len(value) > MAX_PROMPT_CHARACTERS:
        raise PromptSizeError(
            f"AI prompt exceeds the {MAX_PROMPT_CHARACTERS}-character limit"
        )


def validate_source_size(value: Any, limit: int = MAX_SOURCE_CHARACTERS) -> None:
    """Validate JSON/text source size for schemas and service boundaries."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if len(text) > limit:
        raise ValueError(f"AI source exceeds the {limit}-character limit")


def require_source_size(value: Any, limit: int = MAX_SOURCE_CHARACTERS) -> None:
    """Reject oversized stored input before starting an AI stage."""
    try:
        validate_source_size(value, limit)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


class LLMRateLimitError(RuntimeError):
    """An LLM call was refused by the rate or daily spend cap.

    Deliberately not a ``ValueError``: ``complete_json`` retries ValueErrors
    as unreadable model output, and a refused call must fail at once.
    """

    def __init__(self, message: str, *, code: str, retry_after_seconds: float):
        super().__init__(message)
        self.code = code
        self.retry_after_seconds = max(1, math.ceil(retry_after_seconds))


_RATE_WINDOW_SECONDS = 60.0
_DAILY_WINDOW_SECONDS = 24 * 60 * 60.0
#: (monotonic timestamp, estimated tokens) per reserved call, oldest first.
_llm_calls: deque[tuple[float, int]] = deque()
_llm_calls_lock = threading.Lock()


def estimate_call_tokens(messages: Any, kwargs: dict[str, Any]) -> int:
    """Rough token cost of one call: prompt characters / 4 + output cap."""
    characters = 0
    if isinstance(messages, list):
        for message in messages:
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, str):
                characters += len(content)
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        characters += len(part["text"])
    output_cap = kwargs.get("max_tokens") or kwargs.get("max_completion_tokens")
    if not isinstance(output_cap, int) or output_cap <= 0:
        output_cap = 4096
    return math.ceil(characters / 4) + output_cap


def reserve_llm_call(estimated_tokens: int) -> None:
    """Reserve one provider call, or raise :class:`LLMRateLimitError`.

    A refused call reserves nothing. Limits come from settings at call time
    (``LLM_RATE_LIMIT_PER_MINUTE``, ``LLM_DAILY_CALL_LIMIT``,
    ``LLM_DAILY_TOKEN_LIMIT``; 0 disables that limit).
    """
    per_minute = settings.llm_rate_limit_per_minute
    daily_calls = settings.llm_daily_call_limit
    daily_tokens = settings.llm_daily_token_limit
    if per_minute <= 0 and daily_calls <= 0 and daily_tokens <= 0:
        return
    now = time.monotonic()
    with _llm_calls_lock:
        while _llm_calls and _llm_calls[0][0] <= now - _DAILY_WINDOW_SECONDS:
            _llm_calls.popleft()
        if per_minute > 0:
            recent = [
                stamp for stamp, _ in _llm_calls if stamp > now - _RATE_WINDOW_SECONDS
            ]
            if len(recent) >= per_minute:
                retry = recent[0] + _RATE_WINDOW_SECONDS - now
                logger.warning("LLM rate limit hit (%d/min)", per_minute)
                raise LLMRateLimitError(
                    "Too many AI requests. Please wait a minute and try again.",
                    code="rate_limited",
                    retry_after_seconds=retry,
                )
        if daily_calls > 0 and len(_llm_calls) >= daily_calls:
            retry = _llm_calls[0][0] + _DAILY_WINDOW_SECONDS - now
            logger.warning("LLM daily call cap hit (%d/day)", daily_calls)
            raise LLMRateLimitError(
                "The daily AI request limit has been reached. "
                "It resets within 24 hours (LLM_DAILY_CALL_LIMIT).",
                code="spend_cap_exceeded",
                retry_after_seconds=retry,
            )
        if daily_tokens > 0:
            spent = sum(tokens for _, tokens in _llm_calls)
            if spent + estimated_tokens > daily_tokens:
                # Retry when enough of the oldest reservations age out.
                retry = _DAILY_WINDOW_SECONDS
                freed = 0
                for stamp, tokens in _llm_calls:
                    freed += tokens
                    if spent - freed + estimated_tokens <= daily_tokens:
                        retry = stamp + _DAILY_WINDOW_SECONDS - now
                        break
                logger.warning(
                    "LLM daily token cap hit (%d/day, estimated)", daily_tokens
                )
                raise LLMRateLimitError(
                    "The daily AI usage limit has been reached. "
                    "It resets within 24 hours (LLM_DAILY_TOKEN_LIMIT).",
                    code="spend_cap_exceeded",
                    retry_after_seconds=retry,
                )
        _llm_calls.append((now, max(0, estimated_tokens)))


def reset_llm_limits() -> None:
    """Forget all reserved calls (tests)."""
    with _llm_calls_lock:
        _llm_calls.clear()
