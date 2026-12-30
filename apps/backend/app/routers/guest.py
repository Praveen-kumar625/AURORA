# Praveen Kumar Jayswal
"""Stateless guest endpoints: bring your own key, nothing is stored.

Every handler works only on what the request carries — the resume JSON, the
job description, an uploaded file's bytes — and returns its result in the
response. No database row, config value, preview, or queue item is created,
which is what makes these the only AI routes a public guest deployment
(``AURORA_GUEST_MODE=1``, see ``app/guest_mode.py``) exposes.

The LLM endpoints require the per-request BYOK headers
(``x-aurora-llm-provider`` / ``-model`` / ``-api-key`` / ``-api-base``) in
every mode, not just guest mode: a guest call must never spend the
operator's stored/env key. ATS scoring from supplied keywords and PDF
rendering call no model, so they need no headers. Rate/spend limits and the
SSRF endpoint policy are the existing ones, enforced at the LLM choke point
(``app.llm._route_acompletion``) and surfaced by ``AIOperationRoute``.
"""

import copy
import json
import logging
import re
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError

from app.ai_budget import AIOperationDeadlineExceeded, AIOperationRoute
from app.ai_limits import (
    MAX_JOB_CHARACTERS,
    LLMRateLimitError,
    PromptSizeError,
    require_source_size,
)
from app.endpoint_policy import EndpointBlockedError
from app.llm import (
    REQUEST_LLM_HEADERS,
    LLMConfig,
    check_llm_health,
    get_request_llm_config,
    get_request_llm_config_error,
)
from app.pdf_fallback import render_resume_pdf_fallback
from app.routers.resumes import (
    PASSWORD_PDF_DETAIL,
    _read_upload_content,
    _refuse_compound_word_file,
)
from app.schemas.models import ATSScore, ATSSubScores, ResumeData, normalize_resume_data
from app.services.ats import compute_ats_score
from app.services.improver import (
    apply_diffs,
    extract_job_keywords,
    generate_improvements,
    generate_resume_diffs,
    jd_skills_missing_from_resume,
    restore_unsupported_skill_claims,
    verify_diff_result,
)
from app.services.parser import (
    MAX_EXTRACTED_TEXT_BYTES,
    MAX_PDF_PREFLIGHT_PAGES,
    MAX_UNPACKED_DOCUMENT_BYTES,
    DocumentPageLimitError,
    DocumentPasswordError,
    DocumentResourceLimitError,
    DocumentValidationError,
    has_meaningful_resume_content,
    parse_document,
    parse_resume_to_json,
)
from app.services.processing_errors import classify_parse_failure
from app.services.refiner import (
    analyze_keyword_gaps,
    calculate_keyword_match,
    refine_resume,
)
from app.services.resume_preservation import (
    finalize_ai_resume,
    grounding_review_warnings,
)

logger = logging.getLogger(__name__)

router = APIRouter(route_class=AIOperationRoute, prefix="/guest", tags=["Guest"])

#: Guest uploads may be a little larger than the stored-upload cap (4MB):
#: nothing is kept, and the parser's own expanded/text limits still apply.
MAX_GUEST_FILE_SIZE = 5 * 1024 * 1024
GUEST_DOCUMENT_EXTENSIONS = frozenset({".pdf", ".docx", ".txt"})

#: LLM failures the operation route already maps (429/422/504); the rest of
#: a provider failure becomes a generic 502 with a classify code.
_PROPAGATED_LLM_ERRORS = (
    LLMRateLimitError,
    EndpointBlockedError,
    PromptSizeError,
    AIOperationDeadlineExceeded,
)


class GuestTailorRequest(BaseModel):
    """Tailor ``resume_data`` to ``job_description``; nothing is saved."""

    resume_data: dict[str, Any]
    job_description: str
    # Keywords from an earlier guest call, to skip re-extracting them.
    job_keywords: dict[str, Any] | None = None
    prompt_id: str | None = Field(default=None, max_length=64)
    language: str = Field(default="en", max_length=16)


class GuestAtsRequest(BaseModel):
    """Score ``resume_data`` against a job description or its keywords."""

    resume_data: dict[str, Any]
    job_description: str | None = None
    job_keywords: dict[str, Any] | None = None
    # The untailored resume, so missing-but-owned skills read as injectable.
    master_resume_data: dict[str, Any] | None = None


class GuestPdfRequest(BaseModel):
    """Render ``resume_data`` with the plain fallback PDF renderer."""

    resume_data: dict[str, Any]
    page_size: Literal["A4", "Letter"] = "A4"


def _require_request_llm() -> LLMConfig:
    """The BYOK config for this request, or a 422 naming the headers.

    Guest LLM calls never fall back to the operator's stored/env key, in
    guest mode or out of it.
    """
    config = get_request_llm_config()
    if config is None:
        error = get_request_llm_config_error()
        if error is not None:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": error.code,
                    "message": str(error),
                    "fields": list(error.fields),
                },
            )
        raise HTTPException(
            status_code=422,
            detail={
                "code": "byok_headers_required",
                "message": (
                    "This endpoint needs your own LLM key in the "
                    "x-aurora-llm-provider, x-aurora-llm-model and "
                    "x-aurora-llm-api-key headers (plus "
                    "x-aurora-llm-api-base when your provider needs one). "
                    "It is used for this request only and never stored."
                ),
                "fields": list(REQUEST_LLM_HEADERS),
            },
        )
    return config


def _validated_resume_data(
    value: dict[str, Any], *, require_content: bool = True
) -> dict[str, Any]:
    """Resume JSON as the pipeline reads it: size-capped and schema-valid."""
    require_source_size(value)
    try:
        data = ResumeData.model_validate(
            normalize_resume_data(copy.deepcopy(value))
        ).model_dump()
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail="resume_data is not valid structured resume data.",
        ) from error
    if require_content and not has_meaningful_resume_content(data):
        raise HTTPException(
            status_code=422, detail="resume_data has no resume content."
        )
    return data


def _validated_job_description(value: str | None) -> str:
    job_description = (value or "").strip()
    if not job_description:
        raise HTTPException(
            status_code=422, detail="job_description must not be empty."
        )
    require_source_size(job_description, MAX_JOB_CHARACTERS)
    return job_description


def _validated_job_keywords(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """Caller-supplied keywords, narrowed to the fields scoring reads.

    A string where a list belongs would otherwise be read character by
    character by the keyword matchers.
    """
    if value is None:
        return None
    require_source_size(value)
    keywords: dict[str, Any] = {}
    for field in ("required_skills", "preferred_skills", "keywords"):
        items = value.get(field)
        keywords[field] = (
            [item for item in items if isinstance(item, str) and item.strip()]
            if isinstance(items, list)
            else []
        )
    for field in ("role", "company"):
        item = value.get(field)
        if isinstance(item, str) and item.strip():
            keywords[field] = item.strip()
    if not any(
        keywords[field] for field in ("required_skills", "preferred_skills", "keywords")
    ):
        return None
    return keywords


def _ats_score(
    resume_data: dict[str, Any],
    master_data: dict[str, Any],
    job_keywords: dict[str, Any],
) -> tuple[ATSScore, float]:
    """The ATS breakdown for a guest resume, as the tailoring pipeline builds it."""
    gaps = analyze_keyword_gaps(job_keywords, resume_data, master_data)
    match = calculate_keyword_match(resume_data, job_keywords)
    raw = compute_ats_score(
        refined_resume=resume_data,
        job_keywords=job_keywords,
        keyword_match_percentage=match,
        missing_keywords=gaps.non_injectable_keywords,
        injectable_keywords=gaps.injectable_keywords,
    )
    score = ATSScore(
        overall_score=raw["overall_score"],
        sub_scores=ATSSubScores(**raw["sub_scores"]),
        missing_keywords=raw["missing_keywords"],
        injectable_keywords=raw["injectable_keywords"],
        recommendations=raw["recommendations"],
    )
    return score, match


def _llm_failure(error: Exception, action: str) -> HTTPException:
    """A generic 502 for a provider failure; details stay in the log."""
    logger.warning("Guest %s failed: %s", action, error)
    return HTTPException(
        status_code=502,
        detail={
            "code": classify_parse_failure(error),
            "message": (
                f"The model could not {action}. Check the provider, model "
                "and key in your x-aurora-llm-* headers and try again."
            ),
        },
    )


@router.post("/parse-resume")
async def guest_parse_resume(file: UploadFile = File(...)) -> dict[str, Any]:
    """Parse an uploaded PDF/DOCX/TXT resume to structured JSON, storing nothing."""
    _require_request_llm()
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in GUEST_DOCUMENT_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Upload a PDF, DOCX or TXT file.")
    content = await _read_upload_content(file, limit=MAX_GUEST_FILE_SIZE)
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")
    _refuse_compound_word_file(file, content)
    try:
        markdown = await parse_document(content, file.filename or "resume.pdf")
    except DocumentPageLimitError as error:
        raise HTTPException(
            status_code=413,
            detail=(
                f"PDF has more than {MAX_PDF_PREFLIGHT_PAGES} pages. "
                "Please upload a shorter document."
            ),
        ) from error
    except DocumentResourceLimitError as error:
        raise HTTPException(
            status_code=413,
            detail=(
                "Document content is too large to process. "
                f"Maximum expanded size is {MAX_UNPACKED_DOCUMENT_BYTES // (1024 * 1024)}MB "
                f"and extracted text is {MAX_EXTRACTED_TEXT_BYTES // (1024 * 1024)}MB."
            ),
        ) from error
    except DocumentPasswordError as error:
        raise HTTPException(status_code=422, detail=PASSWORD_PDF_DETAIL) from error
    except TimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail="Document conversion timed out. Please try a simpler document.",
        ) from error
    except DocumentValidationError as error:
        logger.info("Guest upload refused as not a readable document: %s", error)
        raise HTTPException(
            status_code=422,
            detail="This file isn't a readable PDF, DOCX or TXT document.",
        ) from error
    except Exception as error:
        logger.exception("Guest document parsing failed")
        raise HTTPException(
            status_code=422,
            detail="We couldn't read the text in this file. Upload a text-based PDF, DOCX or TXT file.",
        ) from error
    if not markdown or not markdown.strip():
        raise HTTPException(
            status_code=422,
            detail=(
                "Could not extract text from the uploaded file. The document "
                "may be image-based or scanned; upload a text-based file."
            ),
        )
    require_source_size(markdown)
    try:
        resume_data = await parse_resume_to_json(markdown)
    except _PROPAGATED_LLM_ERRORS:
        raise
    except Exception as error:
        raise _llm_failure(error, "parse this resume") from error
    return {
        "resume_data": resume_data,
        "raw_text": markdown,
        "filename": file.filename,
        "title": Path(file.filename or "resume").stem,
    }


@router.post("/tailor")
async def guest_tailor(request: GuestTailorRequest) -> dict[str, Any]:
    """Tailor a resume to a job description with the caller's key; save nothing.

    The stored pipeline's diff core, stateless: extract keywords, generate
    verified diffs, apply them, refine (keyword injection, phrase removal,
    master alignment), then the same finalize/unsupported-claim safety nets.
    No writing loop, cover letter, page-fit render, or persistence — those
    belong to the saved-resume flow.
    """
    _require_request_llm()
    original = _validated_resume_data(request.resume_data)
    job_description = _validated_job_description(request.job_description)
    job_keywords = _validated_job_keywords(request.job_keywords)
    try:
        if job_keywords is None:
            job_keywords = await extract_job_keywords(job_description)
        unsupported_skills = jd_skills_missing_from_resume(
            job_keywords, job_description, original
        )
        diff_result = await generate_resume_diffs(
            original_resume=json.dumps(original, ensure_ascii=False),
            job_description=job_description,
            job_keywords=job_keywords,
            language=request.language or "en",
            prompt_id=request.prompt_id,
            original_resume_data=original,
        )
    except _PROPAGATED_LLM_ERRORS:
        raise
    except Exception as error:
        raise _llm_failure(error, "tailor this resume") from error

    improved, applied, rejected = apply_diffs(
        original=original,
        changes=diff_result.changes,
        allow_bullet_reorder=request.prompt_id == "heavy",
        unsupported_skills=unsupported_skills,
    )
    warnings = verify_diff_result(
        original=original,
        result=improved,
        applied_changes=applied,
        job_keywords=job_keywords,
    )
    trusted = copy.deepcopy(improved)
    allow_appended_rows = any(change.action == "append" for change in applied)

    refinement = None
    try:
        refinement = await refine_resume(
            initial_tailored=improved,
            master_resume=original,
            job_description=job_description,
            job_keywords=job_keywords,
        )
        improved = refinement.refined_data
    except _PROPAGATED_LLM_ERRORS:
        raise
    except Exception as error:
        logger.warning("Guest refinement failed, using unrefined result: %s", error)
        warnings.append("REFINEMENT_FAILED: refinement generation failed")

    improved = finalize_ai_resume(
        original,
        improved,
        allow_review_claims=False,
        allow_appended_rows=allow_appended_rows,
    )
    improved = restore_unsupported_skill_claims(trusted, improved, unsupported_skills)
    warnings.extend(grounding_review_warnings(original, improved))
    try:
        tailored = ResumeData.model_validate(
            normalize_resume_data(copy.deepcopy(improved))
        ).model_dump()
    except ValidationError as error:
        raise _llm_failure(error, "tailor this resume") from error

    ats_score, match = _ats_score(tailored, original, job_keywords)
    return {
        "resume_data": tailored,
        "job_keywords": job_keywords,
        "ats_score": ats_score.model_dump(),
        "keyword_match_percentage": match,
        "improvements": generate_improvements(job_keywords),
        "warnings": warnings,
        "changes_applied": len(applied),
        "changes_rejected": len(rejected),
        "refinement": (
            {
                "passes_completed": refinement.passes_completed,
                "passes_attempted": refinement.passes_attempted,
                "keywords_applied": refinement.keywords_applied,
                "final_match_percentage": refinement.final_match_percentage,
            }
            if refinement is not None
            else None
        ),
    }


@router.post("/ats")
async def guest_ats(request: GuestAtsRequest) -> dict[str, Any]:
    """ATS score for a resume against a job description or supplied keywords.

    With ``job_keywords`` this is deterministic and calls no model; with
    only a ``job_description`` the keywords are extracted with the caller's
    BYOK key.
    """
    resume_data = _validated_resume_data(request.resume_data, require_content=False)
    master_data = (
        _validated_resume_data(request.master_resume_data, require_content=False)
        if request.master_resume_data is not None
        else resume_data
    )
    job_keywords = _validated_job_keywords(request.job_keywords)
    if job_keywords is None:
        if not (request.job_description or "").strip():
            raise HTTPException(
                status_code=422,
                detail="Provide job_description or job_keywords to score against.",
            )
        _require_request_llm()
        job_description = _validated_job_description(request.job_description)
        try:
            job_keywords = await extract_job_keywords(job_description)
        except _PROPAGATED_LLM_ERRORS:
            raise
        except Exception as error:
            raise _llm_failure(error, "read this job description") from error
    ats_score, match = _ats_score(resume_data, master_data, job_keywords)
    return {
        "ats_score": ats_score.model_dump(),
        "keyword_match_percentage": match,
        "job_keywords": job_keywords,
    }


@router.post("/pdf")
async def guest_pdf(request: GuestPdfRequest) -> Response:
    """Plain fallback-renderer PDF from resume JSON; no Chromium, no storage."""
    resume_data = _validated_resume_data(request.resume_data)
    pdf_bytes = render_resume_pdf_fallback(
        resume_data, page_size=request.page_size.upper()
    )
    name = str((resume_data.get("personalInfo") or {}).get("name") or "").strip()
    filename = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "resume"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}_resume.pdf"',
            "X-Aurora-PDF-Renderer": "fallback",
        },
    )


class GuestLlmTestRequest(BaseModel):
    """Optional non-secret probe settings; headers stay authoritative.

    The web app sends the form's provider/model/api_base here for display,
    but the probe always uses the BYOK headers (the key is never in a
    body). Only ``reasoning_effort`` is read, so an unsaved effort can be
    tested; present-but-null/empty clears the header's effort.
    """

    reasoning_effort: Literal["minimal", "low", "medium", "high", ""] | None = None


@router.post("/llm-test")
async def guest_llm_test(
    request: GuestLlmTestRequest | None = None,
) -> dict[str, Any]:
    """One minimal completion with the caller's BYOK headers; stores nothing.

    Mirrors ``POST /config/llm-test``: a refused endpoint or key comes back
    as ``healthy: false`` with an ``error_code``, not an HTTP error. The
    existing rate/spend cap and SSRF policy apply to the probe.
    """
    config = _require_request_llm()
    if request is not None and "reasoning_effort" in request.model_fields_set:
        config = config.model_copy(
            update={"reasoning_effort": request.reasoning_effort or None}
        )
    return await check_llm_health(config, test_prompt="Hi", include_details=True)
