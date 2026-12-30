# Praveen Kumar Jayswal
"""PDF downloads on a host with no Chromium (Render native Python).

PDF_RENDERER=fallback must serve both downloads from stored data without
launching a browser; auto mode falls back only when Chromium cannot start,
and a genuine render failure still surfaces as 503.
"""

import io
from typing import Any
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from pdfminer.high_level import extract_text

from app.database import Database
from app.main import app
from app.pdf import PDFBrowserUnavailableError, PDFRenderError
from app.routers import resumes as resumes_router


@pytest.fixture
async def resume_id(isolated_db: Database, sample_resume: dict[str, Any]) -> str:
    resume = await isolated_db.create_resume(
        content="# Resume",
        processed_data=sample_resume,
        processing_status="ready",
        cover_letter="Dear Hiring Manager,\n\nI built APIs at Acme Corp.",
    )
    return resume["resume_id"]


async def _get(path: str) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        return await client.get(path)


async def test_fallback_mode_serves_resume_without_browser(
    resume_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PDF_RENDERER", "fallback")
    render = AsyncMock(side_effect=AssertionError("browser must not launch"))
    monkeypatch.setattr(resumes_router, "render_resume_pdf", render)

    response = await _get(f"/api/v1/resumes/{resume_id}/pdf")

    assert response.status_code == 200
    assert response.headers["x-aurora-pdf-renderer"] == "fallback"
    text = extract_text(io.BytesIO(response.content))
    assert "Jane Doe" in text
    assert "Acme Corp" in text
    render.assert_not_awaited()


async def test_fallback_mode_serves_cover_letter_without_browser(
    resume_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PDF_RENDERER", "fallback")
    render = AsyncMock(side_effect=AssertionError("browser must not launch"))
    monkeypatch.setattr(resumes_router, "render_resume_pdf", render)

    response = await _get(f"/api/v1/resumes/{resume_id}/cover-letter/pdf")

    assert response.status_code == 200
    assert response.headers["x-aurora-pdf-renderer"] == "fallback"
    assert "Dear Hiring Manager," in extract_text(io.BytesIO(response.content))
    render.assert_not_awaited()


async def test_auto_mode_falls_back_when_chromium_cannot_start(
    resume_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PDF_RENDERER", "auto")
    render = AsyncMock(
        side_effect=PDFBrowserUnavailableError("no Chromium on this host")
    )
    monkeypatch.setattr(resumes_router, "render_resume_pdf", render)

    response = await _get(f"/api/v1/resumes/{resume_id}/pdf")

    assert response.status_code == 200
    assert response.headers["x-aurora-pdf-renderer"] == "fallback"
    assert "Jane Doe" in extract_text(io.BytesIO(response.content))


async def test_auto_mode_still_surfaces_real_render_failures(
    resume_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A print-page/frontend failure must not be hidden behind a plainer PDF.
    monkeypatch.setenv("PDF_RENDERER", "auto")
    render = AsyncMock(side_effect=PDFRenderError("print page failed to load"))
    monkeypatch.setattr(resumes_router, "render_resume_pdf", render)

    response = await _get(f"/api/v1/resumes/{resume_id}/pdf")

    assert response.status_code == 503
    assert "print page failed" in response.json()["detail"]


async def test_chromium_mode_never_falls_back(
    resume_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PDF_RENDERER", "chromium")
    render = AsyncMock(
        side_effect=PDFBrowserUnavailableError("no Chromium on this host")
    )
    monkeypatch.setattr(resumes_router, "render_resume_pdf", render)

    response = await _get(f"/api/v1/resumes/{resume_id}/cover-letter/pdf")

    assert response.status_code == 503
    assert "no Chromium" in response.json()["detail"]


async def test_chromium_success_is_labelled_chromium(
    resume_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PDF_RENDERER", raising=False)
    render = AsyncMock(return_value=b"%PDF-chromium")
    monkeypatch.setattr(resumes_router, "render_resume_pdf", render)

    response = await _get(f"/api/v1/resumes/{resume_id}/pdf")

    assert response.status_code == 200
    assert response.headers["x-aurora-pdf-renderer"] == "chromium"
    assert response.content == b"%PDF-chromium"
