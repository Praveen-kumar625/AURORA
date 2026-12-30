# Praveen Kumar Jayswal
"""Public guest mode: BYOK headers, stateless endpoints, shared-route block."""

import asyncio
import copy
import logging
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

import app.llm as llm
from app.ai_limits import reserve_llm_call
from app.config import settings
from app.llm import (
    GuestLLMConfigRequiredError,
    LLMConfig,
    RequestLLMConfigError,
    get_llm_config,
    get_request_llm_config,
    request_llm_config_from_headers,
    reset_request_llm_config,
    set_request_llm_config,
)
from app.main import app, lifespan
from app.schemas.models import ImproveDiffResult, ResumeChange
from app.schemas.refinement import RefinementResult

GUEST_KEY = "sk-guest-key-0123456789abcdef"
OPERATOR_KEY = "sk-operator-key-0123456789abcdef"


def byok_headers(key: str = GUEST_KEY, **overrides: str) -> dict[str, str]:
    headers = {
        "x-aurora-llm-provider": "openai",
        "x-aurora-llm-model": "guest-model",
        "x-aurora-llm-api-key": key,
    }
    headers.update(overrides)
    return headers


@pytest.fixture
def client():
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
def guest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "aurora_guest_mode", True)


@pytest.fixture
def operator_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """An operator key in env settings that guests must never spend."""
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "llm_model", "operator-model")
    monkeypatch.setattr(settings, "llm_api_key", OPERATOR_KEY)


# ---------------------------------------------------------------------------
# Header parsing and get_llm_config preference
# ---------------------------------------------------------------------------


def test_no_byok_headers_means_no_request_config() -> None:
    assert request_llm_config_from_headers({}) is None
    assert request_llm_config_from_headers({"x-aurora-llm-api-key": "  "}) is None


def test_byok_headers_build_a_complete_config() -> None:
    config = request_llm_config_from_headers(
        byok_headers(**{"x-aurora-llm-provider": " OpenAI "})
    )
    assert config is not None
    assert (config.provider, config.model, config.api_key) == (
        "openai",
        "guest-model",
        GUEST_KEY,
    )
    assert config.api_base is None
    # The key never shows in a repr/str that could reach a log.
    assert GUEST_KEY not in repr(config)
    assert GUEST_KEY not in str(config)


@pytest.mark.parametrize(
    ("headers", "fields"),
    [
        ({"x-aurora-llm-api-key": GUEST_KEY}, ("x-aurora-llm-provider",)),
        (
            {"x-aurora-llm-provider": "openai", "x-aurora-llm-model": "m"},
            ("x-aurora-llm-api-key",),
        ),
        (
            {
                "x-aurora-llm-provider": "azure_foundry",
                "x-aurora-llm-model": "m",
                "x-aurora-llm-api-key": GUEST_KEY,
            },
            ("x-aurora-llm-api-base",),
        ),
    ],
)
def test_partial_byok_headers_are_refused_without_echoing_values(
    headers: dict[str, str], fields: tuple[str, ...]
) -> None:
    with pytest.raises(RequestLLMConfigError) as raised:
        request_llm_config_from_headers(headers)
    assert set(fields) <= set(raised.value.fields)
    assert GUEST_KEY not in str(raised.value)


@pytest.mark.parametrize("provider", ["agent", "chatgpt", "claude_cli", "nope"])
def test_byok_headers_refuse_shared_or_unknown_providers(provider: str) -> None:
    with pytest.raises(RequestLLMConfigError):
        request_llm_config_from_headers(
            byok_headers(**{"x-aurora-llm-provider": provider})
        )


def test_keyless_local_provider_needs_no_key() -> None:
    config = request_llm_config_from_headers(
        {
            "x-aurora-llm-provider": "ollama",
            "x-aurora-llm-model": "llama3",
            "x-aurora-llm-api-base": "https://models.example.com",
        }
    )
    assert config is not None
    assert config.api_key == ""


def test_get_llm_config_prefers_request_config_and_reads_no_stored_config(
    operator_key: None,
) -> None:
    token = set_request_llm_config(
        LLMConfig(provider="groq", model="guest-model", api_key=GUEST_KEY)
    )
    try:
        with patch.object(
            llm, "load_config_file", side_effect=AssertionError("stored read")
        ):
            config = get_llm_config()
    finally:
        reset_request_llm_config(token)
    assert (config.provider, config.model, config.api_key) == (
        "groq",
        "guest-model",
        GUEST_KEY,
    )


def test_guest_mode_has_no_env_or_stored_fallback(
    guest: None, operator_key: None
) -> None:
    with patch.object(
        llm, "load_config_file", side_effect=AssertionError("stored read")
    ):
        with pytest.raises(GuestLLMConfigRequiredError):
            get_llm_config()


async def test_request_configs_are_isolated_between_concurrent_tasks() -> None:
    async def resolve(key: str) -> str:
        token = set_request_llm_config(
            LLMConfig(provider="openai", model="m", api_key=key)
        )
        try:
            await asyncio.sleep(0.01)
            return get_llm_config().api_key
        finally:
            reset_request_llm_config(token)

    first, second = await asyncio.gather(resolve("key-one"), resolve("key-two"))
    assert (first, second) == ("key-one", "key-two")
    assert get_request_llm_config() is None


def test_byok_router_is_never_the_cached_router() -> None:
    built: list[object] = []

    def fake_build(config: LLMConfig) -> object:
        router = object()
        built.append(router)
        return router

    cached_before = (llm._router, llm._router_config_key)
    token = set_request_llm_config(
        LLMConfig(provider="openai", model="m", api_key=GUEST_KEY)
    )
    try:
        with patch.object(llm, "_build_router", side_effect=fake_build):
            first, _ = llm.get_router()
            second, _ = llm.get_router()
    finally:
        reset_request_llm_config(token)
    assert first is not second
    assert len(built) == 2
    assert (llm._router, llm._router_config_key) == cached_before


# ---------------------------------------------------------------------------
# Guest-mode route block and status
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/resumes/list"),
        ("POST", "/api/v1/resumes/upload"),
        ("GET", "/api/v1/config/llm-api-key"),
        ("PUT", "/api/v1/config/llm-api-key"),
        ("POST", "/api/v1/config/llm-test"),
        ("GET", "/api/v1/config/api-keys"),
        ("GET", "/api/v1/jobs/queue"),
        ("GET", "/api/v1/applications"),
        ("GET", "/api/v1/config/chatgpt/status"),
        ("POST", "/api/v1/ats/parse-check"),
        ("GET", "/docs"),
        ("GET", "/openapi.json"),
        ("GET", "/auth/callback"),
    ],
)
async def test_guest_mode_blocks_shared_routes(
    client, guest: None, method: str, path: str
) -> None:
    async with client:
        resp = await client.request(method, path, headers=byok_headers())
    assert resp.status_code == 403
    assert resp.json()["code"] == "guest_mode_restricted"
    assert GUEST_KEY not in resp.text


async def test_shared_routes_answer_outside_guest_mode(client) -> None:
    async with client:
        resp = await client.get("/api/v1/config/llm-api-key")
    assert resp.status_code == 200


async def test_guest_health_status_and_root(
    client, guest: None, operator_key: None
) -> None:
    with patch(
        "app.routers.health.get_llm_config",
        side_effect=AssertionError("stored config read"),
    ):
        async with client:
            health = await client.get("/api/v1/health")
            bare = await client.get("/api/v1/status")
            with_key = await client.get("/api/v1/status", headers=byok_headers())
            root = await client.get("/")
    assert health.json() == {"status": "healthy"}
    assert bare.json()["guest_mode"] is True
    assert bare.json()["llm_configured"] is False
    assert bare.json()["status"] == "setup_required"
    assert bare.json()["database_stats"]["available"] is False
    assert bare.json()["has_master_resume"] is False
    assert with_key.json()["llm_configured"] is True
    assert with_key.json()["status"] == "ready"
    assert root.json()["guest_mode"] is True
    assert OPERATOR_KEY not in bare.text + with_key.text


async def test_guest_lifespan_skips_database_and_queue(
    guest: None, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    data_dir = tmp_path / "never-created"
    monkeypatch.setattr(settings, "data_dir", data_dir)
    async with lifespan(app):
        pass
    assert not data_dir.exists()


async def test_invalid_byok_headers_are_422_without_the_key(
    client, guest: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        async with client:
            resp = await client.post(
                "/api/v1/guest/llm-test",
                headers={"x-aurora-llm-api-key": GUEST_KEY},
            )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "invalid_byok_headers"
    assert "x-aurora-llm-provider" in resp.json()["detail"]["fields"]
    assert GUEST_KEY not in resp.text
    assert GUEST_KEY not in caplog.text


async def test_partial_byok_headers_do_not_break_non_llm_routes(
    client, guest: None, sample_resume: dict
) -> None:
    """A half-configured browser provider rides on every call; status and
    PDF (no model) still answer, and status does not claim a usable key."""
    partial = {"x-aurora-llm-provider": "chatgpt", "x-aurora-llm-model": "gpt"}
    async with client:
        status = await client.get("/api/v1/status", headers=partial)
        pdf = await client.post(
            "/api/v1/guest/pdf",
            headers=partial,
            json={"resume_data": sample_resume},
        )
        tailor = await client.post(
            "/api/v1/guest/tailor",
            headers=partial,
            json={"resume_data": sample_resume, "job_description": "Python role"},
        )
    assert status.status_code == 200
    assert status.json()["llm_configured"] is False
    assert pdf.status_code == 200
    assert tailor.status_code == 422
    assert tailor.json()["detail"]["code"] == "invalid_byok_headers"


def test_reasoning_effort_header_is_optional_and_validated() -> None:
    config = request_llm_config_from_headers(
        byok_headers(**{"x-aurora-llm-reasoning-effort": "Low"})
    )
    assert config is not None
    assert config.reasoning_effort == "low"
    with pytest.raises(RequestLLMConfigError):
        request_llm_config_from_headers(
            byok_headers(**{"x-aurora-llm-reasoning-effort": "extreme"})
        )


async def test_cors_preflight_allows_byok_headers(client, guest: None) -> None:
    async with client:
        resp = await client.options(
            "/api/v1/guest/pdf",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": (
                    "content-type,x-aurora-llm-provider,x-aurora-llm-model,"
                    "x-aurora-llm-api-key,x-aurora-llm-api-base"
                ),
            },
        )
    assert resp.status_code == 200
    allowed = resp.headers["access-control-allow-headers"].lower()
    assert "x-aurora-llm-api-key" in allowed


# ---------------------------------------------------------------------------
# Guest endpoints
# ---------------------------------------------------------------------------


async def test_guest_parse_resume_txt_stores_nothing(
    client, guest: None, sample_resume: dict, isolated_db
) -> None:
    with (
        patch(
            "app.routers.guest.parse_resume_to_json",
            new_callable=AsyncMock,
            return_value=sample_resume,
        ) as parse_json,
        patch.object(llm, "save_config_file") as save_config,
    ):
        async with client:
            resp = await client.post(
                "/api/v1/guest/parse-resume",
                headers=byok_headers(),
                files={
                    "file": (
                        "resume.txt",
                        b"Jane Doe\nSenior Backend Engineer\nPython, FastAPI\n",
                        "text/plain",
                    )
                },
            )
    assert resp.status_code == 200
    assert resp.json()["resume_data"]["personalInfo"]["name"] == "Jane Doe"
    assert "Jane Doe" in resp.json()["raw_text"]
    assert resp.json()["title"] == "resume"
    assert "Jane Doe" in parse_json.await_args.args[0]
    save_config.assert_not_called()
    assert not (settings.data_dir / "config.json").exists()
    stats = await isolated_db.get_stats()
    assert stats["total_resumes"] == 0
    assert get_request_llm_config() is None


async def test_guest_parse_resume_pdf_and_docx(
    client, guest: None, sample_resume: dict
) -> None:
    import io

    from docx import Document

    from app.pdf_fallback import render_resume_pdf_fallback

    document = Document()
    document.add_paragraph("Jane Doe")
    document.add_paragraph("Senior Backend Engineer, Python and FastAPI")
    docx_buffer = io.BytesIO()
    document.save(docx_buffer)
    uploads = [
        ("resume.pdf", render_resume_pdf_fallback(sample_resume), "application/pdf"),
        (
            "resume.docx",
            docx_buffer.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
    ]
    with patch(
        "app.routers.guest.parse_resume_to_json",
        new_callable=AsyncMock,
        return_value=sample_resume,
    ) as parse_json:
        async with client:
            for filename, content, content_type in uploads:
                resp = await client.post(
                    "/api/v1/guest/parse-resume",
                    headers=byok_headers(),
                    files={"file": (filename, content, content_type)},
                )
                assert resp.status_code == 200, resp.text
                assert "Jane Doe" in resp.json()["raw_text"]
    assert parse_json.await_count == 2


async def test_guest_parse_resume_requires_byok_and_valid_file(
    client, guest: None
) -> None:
    async with client:
        no_key = await client.post(
            "/api/v1/guest/parse-resume",
            files={"file": ("resume.txt", b"Jane Doe", "text/plain")},
        )
        wrong_type = await client.post(
            "/api/v1/guest/parse-resume",
            headers=byok_headers(),
            files={"file": ("resume.exe", b"MZ", "application/octet-stream")},
        )
        empty = await client.post(
            "/api/v1/guest/parse-resume",
            headers=byok_headers(),
            files={"file": ("resume.txt", b"", "text/plain")},
        )
        too_large = await client.post(
            "/api/v1/guest/parse-resume",
            headers=byok_headers(),
            files={
                "file": (
                    "resume.txt",
                    b"x" * (5 * 1024 * 1024 + 1),
                    "text/plain",
                )
            },
        )
        invalid_pdf = await client.post(
            "/api/v1/guest/parse-resume",
            headers=byok_headers(),
            files={"file": ("resume.pdf", b"not a pdf", "application/pdf")},
        )
    assert no_key.status_code == 422
    assert no_key.json()["detail"]["code"] == "byok_headers_required"
    assert wrong_type.status_code == 400
    assert empty.status_code == 400
    assert too_large.status_code == 413
    assert invalid_pdf.status_code == 422


async def test_guest_tailor_uses_pipeline_helpers_and_stores_nothing(
    client,
    guest: None,
    sample_resume: dict,
    sample_job_description: str,
    sample_job_keywords: dict,
    isolated_db,
) -> None:
    tailored_summary = (
        "Senior backend engineer with 6 years building Python and FastAPI "
        "microservices on AWS."
    )
    diffs = ImproveDiffResult(
        changes=[
            ResumeChange(
                path="summary",
                action="replace",
                original=sample_resume["summary"],
                value=tailored_summary,
                reason="Match the job description",
            )
        ]
    )

    async def refine(**kwargs) -> RefinementResult:
        return RefinementResult(
            refined_data=copy.deepcopy(kwargs["initial_tailored"]),
            passes_completed=1,
            passes_attempted=1,
            final_match_percentage=50.0,
        )

    with (
        patch(
            "app.routers.guest.extract_job_keywords",
            new_callable=AsyncMock,
            return_value=sample_job_keywords,
        ) as extract,
        patch(
            "app.routers.guest.generate_resume_diffs",
            new_callable=AsyncMock,
            return_value=diffs,
        ),
        patch("app.routers.guest.refine_resume", side_effect=refine),
    ):
        async with client:
            resp = await client.post(
                "/api/v1/guest/tailor",
                headers=byok_headers(),
                json={
                    "resume_data": sample_resume,
                    "job_description": sample_job_description,
                },
            )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["resume_data"]["summary"] == tailored_summary
    assert body["job_keywords"]["required_skills"]
    assert body["ats_score"]["overall_score"] > 0
    assert body["changes_applied"] == 1
    extract.assert_awaited_once()
    stats = await isolated_db.get_stats()
    assert stats["total_resumes"] == 0
    assert stats["total_jobs"] == 0
    assert GUEST_KEY not in resp.text


async def test_guest_tailor_requires_byok_and_valid_input(
    client, guest: None, sample_resume: dict
) -> None:
    with patch(
        "app.routers.guest.extract_job_keywords", new_callable=AsyncMock
    ) as extract:
        async with client:
            no_key = await client.post(
                "/api/v1/guest/tailor",
                json={"resume_data": sample_resume, "job_description": "Python role"},
            )
            empty_jd = await client.post(
                "/api/v1/guest/tailor",
                headers=byok_headers(),
                json={"resume_data": sample_resume, "job_description": "  "},
            )
            empty_resume = await client.post(
                "/api/v1/guest/tailor",
                headers=byok_headers(),
                json={"resume_data": {}, "job_description": "Python role"},
            )
    assert no_key.status_code == 422
    assert no_key.json()["detail"]["code"] == "byok_headers_required"
    assert empty_jd.status_code == 422
    assert empty_resume.status_code == 422
    extract.assert_not_awaited()


async def test_guest_ats_with_supplied_keywords_needs_no_key(
    client, guest: None, sample_resume: dict, sample_job_keywords: dict
) -> None:
    async with client:
        resp = await client.post(
            "/api/v1/guest/ats",
            json={"resume_data": sample_resume, "job_keywords": sample_job_keywords},
        )
        neither = await client.post(
            "/api/v1/guest/ats", json={"resume_data": sample_resume}
        )
        jd_without_key = await client.post(
            "/api/v1/guest/ats",
            json={"resume_data": sample_resume, "job_description": "Python role"},
        )
    assert resp.status_code == 200
    assert resp.json()["ats_score"]["overall_score"] > 0
    assert "Kubernetes" in resp.json()["ats_score"]["missing_keywords"]
    assert neither.status_code == 422
    assert jd_without_key.status_code == 422
    assert jd_without_key.json()["detail"]["code"] == "byok_headers_required"


async def test_guest_ats_extracts_keywords_with_byok(
    client, guest: None, sample_resume: dict, sample_job_keywords: dict
) -> None:
    with patch(
        "app.routers.guest.extract_job_keywords",
        new_callable=AsyncMock,
        return_value=sample_job_keywords,
    ):
        async with client:
            resp = await client.post(
                "/api/v1/guest/ats",
                headers=byok_headers(),
                json={
                    "resume_data": sample_resume,
                    "job_description": "Senior Backend Engineer, Python and FastAPI",
                },
            )
    assert resp.status_code == 200
    assert resp.json()["job_keywords"]["required_skills"]


async def test_guest_pdf_fallback_renderer_needs_no_key(
    client, guest: None, sample_resume: dict
) -> None:
    async with client:
        resp = await client.post(
            "/api/v1/guest/pdf", json={"resume_data": sample_resume}
        )
        empty = await client.post("/api/v1/guest/pdf", json={"resume_data": {}})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["x-aurora-pdf-renderer"] == "fallback"
    assert "Jane_Doe_resume.pdf" in resp.headers["content-disposition"]
    assert resp.content.startswith(b"%PDF")
    assert empty.status_code == 422


async def test_guest_llm_test_uses_only_the_header_key(
    client, guest: None, operator_key: None
) -> None:
    seen: list[LLMConfig] = []

    async def probe(config: LLMConfig, **kwargs) -> dict:
        seen.append(config)
        return {"healthy": True, "provider": config.provider, "model": config.model}

    with patch("app.routers.guest.check_llm_health", side_effect=probe):
        async with client:
            resp = await client.post(
                "/api/v1/guest/llm-test",
                headers=byok_headers(**{"x-aurora-llm-reasoning-effort": "high"}),
                json={"provider": "openai", "reasoning_effort": "low"},
            )
            no_key = await client.post("/api/v1/guest/llm-test")
    assert resp.status_code == 200
    assert resp.json()["healthy"] is True
    assert [(c.provider, c.model, c.api_key) for c in seen] == [
        ("openai", "guest-model", GUEST_KEY)
    ]
    # The body's unsaved reasoning effort wins over the header's.
    assert seen[0].reasoning_effort == "low"
    assert no_key.status_code == 422
    assert GUEST_KEY not in resp.text
    assert get_request_llm_config() is None


async def test_concurrent_guest_requests_keep_their_own_keys(
    client, guest: None
) -> None:
    async def probe(config: LLMConfig, **kwargs) -> dict:
        await asyncio.sleep(0.01)
        return {"healthy": True, "model": config.model, "key": config.api_key}

    with patch("app.routers.guest.check_llm_health", side_effect=probe):
        async with client:
            first, second = await asyncio.gather(
                client.post(
                    "/api/v1/guest/llm-test",
                    headers=byok_headers(
                        "key-one-0123456789", **{"x-aurora-llm-model": "model-one"}
                    ),
                ),
                client.post(
                    "/api/v1/guest/llm-test",
                    headers=byok_headers(
                        "key-two-0123456789", **{"x-aurora-llm-model": "model-two"}
                    ),
                ),
            )
    assert (first.json()["model"], first.json()["key"]) == (
        "model-one",
        "key-one-0123456789",
    )
    assert (second.json()["model"], second.json()["key"]) == (
        "model-two",
        "key-two-0123456789",
    )


async def test_guest_llm_test_private_endpoint_blocked_by_ssrf_policy(
    client, guest: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Even the operator's private-endpoint opt-in must not open a public
    # SSRF route when the Base URL is caller-supplied.
    monkeypatch.setattr(settings, "aurora_allow_private_llm_endpoints", True)
    async with client:
        resp = await client.post(
            "/api/v1/guest/llm-test",
            headers=byok_headers(
                **{
                    "x-aurora-llm-api-base": (
                        "http://169.254.169.254/latest/meta-data/"
                    )
                }
            ),
        )
    assert resp.status_code == 200
    assert resp.json()["healthy"] is False
    assert resp.json()["error_code"] == "endpoint_blocked"
    assert GUEST_KEY not in resp.text


async def test_guest_llm_test_is_rate_limited(
    client, guest: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "llm_rate_limit_per_minute", 1)
    reserve_llm_call(10)  # the one allowed call this minute
    async with client:
        resp = await client.post("/api/v1/guest/llm-test", headers=byok_headers())
    assert resp.status_code == 200
    assert resp.json()["healthy"] is False
    assert resp.json()["error_code"] == "rate_limited"
    assert resp.json()["retry_after_seconds"] >= 1
