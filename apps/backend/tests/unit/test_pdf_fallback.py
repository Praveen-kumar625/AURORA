# Praveen Kumar Jayswal
"""Stdlib fallback PDF: valid file, selectable text, resume structure kept."""

import io
from pathlib import Path
from typing import Any

import pytest
from pdfminer.high_level import extract_text

from app.pdf import PDFBrowserUnavailableError, PDFRenderError, pdf_renderer_mode
from app.pdf_fallback import (
    extract_resume_data,
    render_cover_letter_pdf_fallback,
    render_resume_pdf_fallback,
)

REPO_ROOT = Path(__file__).resolve().parents[4]


def _text(pdf: bytes) -> str:
    assert pdf.startswith(b"%PDF-")
    assert pdf.rstrip().endswith(b"%%EOF")
    return extract_text(io.BytesIO(pdf))


def test_resume_pdf_has_selectable_text_for_every_section(
    sample_resume: dict[str, Any],
) -> None:
    text = _text(render_resume_pdf_fallback(sample_resume))
    for expected in (
        "Jane Doe",
        "Senior Backend Engineer",
        "jane@example.com",
        "SUMMARY",
        "EXPERIENCE",
        "Acme Corp",
        "Built REST APIs serving 50K requests/day",
        "EDUCATION",
        "MIT",
        "PROJECTS",
        "OpenAPI Generator",
        "Technical Skills: Python, FastAPI",
        "AWS Solutions Architect Associate",
    ):
        assert expected in text


def test_hidden_sections_and_custom_sections_follow_section_meta(
    sample_resume: dict[str, Any],
) -> None:
    sample_resume["sectionMeta"] = [
        {"key": "personalInfo", "displayName": "Personal Info", "order": 0},
        {"key": "workExperience", "displayName": "Experience", "order": 1},
        {
            "key": "education",
            "displayName": "Education",
            "order": 2,
            "isVisible": False,
        },
        {"key": "volunteering", "displayName": "Volunteering", "order": 3},
    ]
    sample_resume["customSections"] = {
        "volunteering": {"sectionType": "stringList", "strings": ["NCC cadet"]}
    }
    text = _text(render_resume_pdf_fallback(sample_resume))
    assert "VOLUNTEERING" in text
    assert "NCC cadet" in text
    assert "MIT" not in text  # hidden section stays out of the export


def test_unicode_punctuation_maps_and_unsupported_text_does_not_crash() -> None:
    data = {
        "personalInfo": {"name": "Test (User) \\ Name"},
        "summary": "Saved \u20b950,000 \u2014 cut latency \u2192 fast. \u4e2d\u6587",
    }
    text = _text(render_resume_pdf_fallback(data))
    assert "Rs. 50,000 - cut latency -> fast." in text
    assert "Test (User)" in text  # PDF string escaping keeps parens literal


def test_long_resume_paginates_without_losing_entries() -> None:
    data = {
        "personalInfo": {"name": "Jane Doe"},
        "workExperience": [
            {
                "title": f"Role {index}",
                "company": "Acme",
                "years": "2020",
                "description": ["Did substantial work on systems. " * 10],
            }
            for index in range(40)
        ],
    }
    pdf = render_resume_pdf_fallback(data, page_size="LETTER")
    text = _text(pdf)
    assert "Role 0" in text
    assert "Role 39" in text
    assert text.count("\x0c") >= 2  # form feeds between extracted pages


def test_cover_letter_pdf_keeps_paragraphs_and_sender_header(
    sample_resume: dict[str, Any],
) -> None:
    pdf = render_cover_letter_pdf_fallback(
        "Dear Hiring Manager,\n\nI built **SevaSarthi** for citizens.\n\n"
        "Sincerely,\nJane",
        sample_resume,
    )
    text = _text(pdf)
    assert "Jane Doe" in text
    assert "Dear Hiring Manager," in text
    assert "I built SevaSarthi for citizens." in text  # markdown stripped


def test_extract_resume_data_mirrors_print_page_lookup() -> None:
    assert extract_resume_data({"processed_data": {"a": 1}}) == {"a": 1}
    assert extract_resume_data({"content": '{"a": 1}'}) == {"a": 1}
    assert extract_resume_data({"content": "# markdown resume"}) is None
    assert extract_resume_data({"processed_data": None, "content": ""}) is None


def test_browser_unavailable_is_a_render_error_subclass() -> None:
    # Existing callers catching PDFRenderError keep working unchanged.
    assert issubclass(PDFBrowserUnavailableError, PDFRenderError)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, "auto"),
        ("auto", "auto"),
        ("CHROMIUM", "chromium"),
        (" fallback ", "fallback"),
        ("banana", "auto"),
    ],
)
def test_pdf_renderer_mode_parsing(
    monkeypatch: pytest.MonkeyPatch, raw: str | None, expected: str
) -> None:
    if raw is None:
        monkeypatch.delenv("PDF_RENDERER", raising=False)
    else:
        monkeypatch.setenv("PDF_RENDERER", raw)
    assert pdf_renderer_mode() == expected


def test_render_blueprint_uses_native_python_with_fallback() -> None:
    blueprint = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "runtime: python" in blueprint
    assert "rootDir: apps/backend" in blueprint
    assert "uvicorn app.main:app --host 0.0.0.0 --port $PORT" in blueprint
    assert "healthCheckPath: /api/v1/health" in blueprint
    # The whole point: no Chromium on native Python, so fallback is pinned.
    assert "key: PDF_RENDERER" in blueprint
    assert "value: fallback" in blueprint


def test_backend_dockerfile_keeps_chromium_without_touching_root_image() -> None:
    dockerfile = (REPO_ROOT / "Dockerfile.backend").read_text(encoding="utf-8")
    assert "chromium" in dockerfile
    assert "PDF_RENDERER=auto" in dockerfile
    assert "apps/backend/app" in dockerfile
    assert "${PORT:-8000}" in dockerfile
    # The existing combined image still exists alongside it.
    assert (REPO_ROOT / "Dockerfile").exists()
