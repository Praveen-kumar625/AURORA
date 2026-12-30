// Praveen Kumar Jayswal
/**
 * Guest-mode API helpers.
 *
 * The backend guest endpoints are stateless: the resume data travels in the
 * request body and the BYOK LLM configuration travels in headers (injected
 * by `apiFetch` from browser storage — see lib/guest-storage.ts). Nothing
 * here reads or writes a server-side resume or key store; callers persist
 * results with the guest-storage CRUD helpers.
 *
 *   POST /guest/parse-resume   multipart file (.pdf/.docx/.txt; pasted text
 *                              is uploaded as a .txt file)
 *   POST /guest/tailor         JSON { resume_data, job_description, ... }
 *   POST /guest/ats            JSON { resume_data, job_description }
 *   POST /guest/pdf            JSON { resume_data, ... } -> PDF bytes
 *   POST /guest/llm-test       JSON non-secret config; key only in headers
 *
 * Response envelopes are normalized defensively (`data`, `resume_data`,
 * `tailored_data`, ...): the guest endpoints are new, and the flow should
 * keep working if the envelope gains a wrapper field.
 */

import { apiError, apiFetch } from './client';
import { byokHeaders, getGuestLlmConfig, type ByokConfigOverride } from '../guest-storage';

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

/** First present field among `names`, looking one `data` wrapper deep. */
function pick(payload: unknown, names: string[]): unknown {
  if (!isRecord(payload)) return undefined;
  for (const name of names) {
    if (payload[name] !== undefined && payload[name] !== null) return payload[name];
  }
  if (isRecord(payload.data)) return pick(payload.data, names);
  return undefined;
}

/** Numeric score from `ats_score` (a number, or an ATSScore object). */
function scoreValue(payload: unknown): number | null {
  const raw = pick(payload, ['ats_score', 'score', 'overall_score']);
  if (typeof raw === 'number') return raw;
  if (isRecord(raw) && typeof raw.overall_score === 'number') return raw.overall_score;
  const match = pick(payload, ['keyword_match_percentage']);
  return typeof match === 'number' ? match : null;
}

/** Keyword strings from a list, or from a job_keywords dict of lists. */
function keywordList(payload: unknown): string[] | undefined {
  const raw = pick(payload, ['keywords', 'job_keywords']);
  if (Array.isArray(raw)) return raw.filter((k): k is string => typeof k === 'string');
  if (isRecord(raw)) {
    const all = Object.values(raw).flatMap((value) =>
      Array.isArray(value) ? value.filter((k): k is string => typeof k === 'string') : []
    );
    return all.length ? all : undefined;
  }
  return undefined;
}

async function postGuestJson<T>(endpoint: string, body: unknown, fallback: string): Promise<T> {
  const res = await apiFetch(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(body),
  });
  if (!res.ok) throw await apiError(res, `${fallback} (status ${res.status}).`);
  return (await res.json()) as T;
}

export interface GuestParseResult {
  /** Parsed resume data, ready to save with createGuestResume. */
  data: unknown;
  rawText?: string;
  title?: string;
  /** The endpoint's full response, for fields this helper does not model. */
  raw: unknown;
}

/**
 * Parse an uploaded resume file (or pasted text) into structured resume
 * data. The file is sent for this request only; saving the result is the
 * caller's job (browser storage).
 */
export async function guestParseResume(
  input: File | { text: string; filename?: string }
): Promise<GuestParseResult> {
  // The endpoint takes a file only; pasted text rides as a .txt upload.
  const file =
    typeof File !== 'undefined' && input instanceof File
      ? input
      : new File(
          [(input as { text: string }).text],
          (input as { filename?: string }).filename ?? 'resume.txt',
          {
            type: 'text/plain',
          }
        );
  const form = new FormData();
  form.append('file', file);
  const res = await apiFetch('/guest/parse-resume', {
    method: 'POST',
    credentials: 'include',
    body: form,
  });
  if (!res.ok) throw await apiError(res, `Failed to parse resume (status ${res.status}).`);
  const payload: unknown = await res.json();

  const data =
    pick(payload, ['resume_data', 'processed_resume', 'parsed_resume', 'resume']) ??
    (isRecord(payload) ? payload.data : undefined) ??
    payload;
  const rawText = pick(payload, ['raw_text', 'rawText', 'text']);
  const title = pick(payload, ['title', 'filename']);
  return {
    data,
    ...(typeof rawText === 'string' ? { rawText } : {}),
    ...(typeof title === 'string' ? { title } : {}),
    raw: payload,
  };
}

export interface GuestTailorInput {
  resumeData: unknown;
  jobDescription: string;
  promptId?: string;
  /** Extra endpoint fields (length options, forced keywords, ...) verbatim. */
  extra?: Record<string, unknown>;
}

export interface GuestTailorResult {
  /** Tailored resume data, ready to save with createGuestTailored. */
  data: unknown;
  atsScore?: number | null;
  keywords?: string[];
  raw: unknown;
}

/** Tailor a locally stored resume against a job description. */
export async function guestTailor(input: GuestTailorInput): Promise<GuestTailorResult> {
  const payload = await postGuestJson<unknown>(
    '/guest/tailor',
    {
      resume_data: input.resumeData,
      job_description: input.jobDescription,
      ...(input.promptId ? { prompt_id: input.promptId } : {}),
      ...input.extra,
    },
    'Failed to tailor resume'
  );
  const data =
    pick(payload, ['tailored_data', 'improved_data', 'tailored_resume', 'resume_data', 'resume']) ??
    (isRecord(payload) ? payload.data : undefined) ??
    payload;
  const keywords = keywordList(payload);
  return {
    data,
    atsScore: scoreValue(payload),
    ...(keywords ? { keywords } : {}),
    raw: payload,
  };
}

export interface GuestAtsResult {
  score: number | null;
  /** The endpoint's full report (checks, matched/missing keywords, ...). */
  report: unknown;
}

/** Score a locally stored resume against a job description. */
export async function guestAts(input: {
  resumeData: unknown;
  jobDescription: string;
  extra?: Record<string, unknown>;
}): Promise<GuestAtsResult> {
  const payload = await postGuestJson<unknown>(
    '/guest/ats',
    {
      resume_data: input.resumeData,
      job_description: input.jobDescription,
      ...input.extra,
    },
    'Failed to score resume'
  );
  return { score: scoreValue(payload), report: payload };
}

export interface GuestPdfInput {
  resumeData: unknown;
  /** Template/page-fit settings, forwarded verbatim (see toPageFitSettings). */
  settings?: Record<string, unknown>;
  extra?: Record<string, unknown>;
}

/**
 * Render a locally stored resume to PDF. Accepts raw PDF bytes, or a JSON
 * envelope carrying base64 (`pdf_base64`), whichever the endpoint returns.
 */
export async function guestPdf(input: GuestPdfInput): Promise<Blob> {
  const res = await apiFetch('/guest/pdf', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify({
      resume_data: input.resumeData,
      // The guest renderer takes a page size; template settings stay local.
      page_size: input.settings?.pageSize === 'LETTER' ? 'Letter' : 'A4',
      ...input.extra,
    }),
  });
  if (!res.ok) throw await apiError(res, `Failed to render PDF (status ${res.status}).`);

  const contentType = res.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    const payload = (await res.json()) as unknown;
    const base64 = pick(payload, ['pdf_base64', 'base64', 'pdf']);
    if (typeof base64 === 'string' && base64) {
      const binary = atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
      return new Blob([bytes], { type: 'application/pdf' });
    }
    throw new Error('The PDF endpoint returned JSON without PDF data.');
  }
  return res.blob();
}

export interface GuestLlmTestResult {
  healthy: boolean;
  provider: string;
  model: string;
  error?: string;
  error_code?: string;
  response_model?: string;
  warning?: string;
  warning_code?: string;
  test_prompt?: string;
  model_output?: string;
  reasoning_content?: string | null;
  error_detail?: string;
}

/**
 * Test the BYOK configuration. With no override the stored browser config
 * rides in the injected headers; an override (settings page, unsaved form
 * values) is sent as explicit headers so the stored config is untouched.
 * The API key is never placed in the request body.
 */
export async function guestLlmTest(override?: ByokConfigOverride): Promise<GuestLlmTestResult> {
  const stored = getGuestLlmConfig();
  const provider = override?.provider ?? stored?.provider ?? '';
  const model = override?.model ?? stored?.model ?? '';
  const res = await apiFetch('/guest/llm-test', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(override ? byokHeaders(override) : {}),
    },
    credentials: 'include',
    body: JSON.stringify({
      provider,
      model,
      api_base: override && 'api_base' in override ? override.api_base : (stored?.api_base ?? null),
      reasoning_effort:
        override && 'reasoning_effort' in override
          ? override.reasoning_effort
          : (stored?.reasoning_effort ?? null),
    }),
  });
  if (!res.ok) throw await apiError(res, `Failed to test LLM connection (status ${res.status}).`);
  return (await res.json()) as GuestLlmTestResult;
}
