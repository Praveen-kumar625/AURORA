// Praveen Kumar Jayswal
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch, apiPost, withByokHeaders } from '@/lib/api/client';
import {
  clearAllApiKeys,
  deleteApiKey,
  fetchApiKeyStatus,
  fetchLlmConfig,
  testLlmConnection,
  updateApiKeys,
  updateLlmConfig,
} from '@/lib/api/config';
import { guestAts, guestParseResume, guestPdf, guestTailor } from '@/lib/api/guest';
import {
  BYOK_HEADERS,
  clearGuestData,
  getGuestApiKey,
  saveGuestLlmConfig,
  setGuestApiKey,
} from '@/lib/guest-storage';

/**
 * Guest mode wiring: apiFetch injects the browser-stored BYOK headers,
 * settings' config functions never touch the network for saves, and the
 * guest helpers hit the stateless /guest/* endpoints with the key only in
 * headers. `fetch` is stubbed; nothing leaves the test.
 */

let fetchMock: ReturnType<typeof vi.fn>;

function lastInit(): RequestInit {
  return fetchMock.mock.calls[fetchMock.mock.calls.length - 1][1] as RequestInit;
}

function lastHeaders(): Record<string, string> {
  return lastInit().headers as Record<string, string>;
}

beforeEach(() => {
  localStorage.clear();
  clearGuestData();
  fetchMock = vi.fn().mockResolvedValue(new Response('{}', { status: 200 }));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function configureBrowserKey() {
  saveGuestLlmConfig({
    provider: 'openai',
    model: 'gpt-4o',
    api_base: null,
    reasoning_effort: 'low',
  });
  setGuestApiKey('openai', 'sk-browser');
}

describe('apiFetch BYOK header injection', () => {
  it('injects stored BYOK headers on API calls', async () => {
    configureBrowserKey();
    await apiFetch('/status');
    const headers = lastHeaders();
    expect(headers[BYOK_HEADERS.provider]).toBe('openai');
    expect(headers[BYOK_HEADERS.model]).toBe('gpt-4o');
    expect(headers[BYOK_HEADERS.apiKey]).toBe('sk-browser');
    expect(headers[BYOK_HEADERS.reasoningEffort]).toBe('low');
  });

  it('injects on apiPost while keeping Content-Type', async () => {
    configureBrowserKey();
    await apiPost('/guest/tailor', { resume_data: {}, job_description: 'JD' });
    const headers = lastHeaders();
    expect(headers['Content-Type']).toBe('application/json');
    expect(headers[BYOK_HEADERS.apiKey]).toBe('sk-browser');
  });

  it('lets explicit caller headers win over stored ones', async () => {
    configureBrowserKey();
    await apiFetch('/guest/llm-test', {
      method: 'POST',
      headers: { [BYOK_HEADERS.apiKey]: 'sk-typed', 'Content-Type': 'application/json' },
    });
    expect(lastHeaders()[BYOK_HEADERS.apiKey]).toBe('sk-typed');
    expect(lastHeaders()[BYOK_HEADERS.provider]).toBe('openai');
  });

  it('never sends the key to an absolute third-party URL', async () => {
    configureBrowserKey();
    await apiFetch('https://example.com/x');
    expect(lastInit().headers).toBeUndefined();
  });

  it('sends no BYOK headers when nothing is configured', async () => {
    await apiFetch('/status');
    expect(lastInit().headers).toBeUndefined();
  });

  it('withByokHeaders preserves Headers and array shapes', () => {
    const stored = { [BYOK_HEADERS.apiKey]: 'sk-stored', [BYOK_HEADERS.provider]: 'openai' };
    const fromHeaders = withByokHeaders(
      new Headers({ [BYOK_HEADERS.apiKey]: 'sk-caller' }),
      stored
    ) as Headers;
    expect(fromHeaders.get(BYOK_HEADERS.apiKey)).toBe('sk-caller');
    expect(fromHeaders.get(BYOK_HEADERS.provider)).toBe('openai');

    const fromArray = withByokHeaders([['Content-Type', 'application/json']], stored) as Headers;
    expect(fromArray.get('Content-Type')).toBe('application/json');
    expect(fromArray.get(BYOK_HEADERS.apiKey)).toBe('sk-stored');
  });
});

describe('settings config functions are browser-only', () => {
  it('saves and loads LLM config + keys with zero network calls', async () => {
    await updateApiKeys({ openai: 'sk-one', google: 'sk-two' });
    await updateLlmConfig({ provider: 'gemini', model: 'gemini-3-flash-preview' });

    expect(fetchMock).not.toHaveBeenCalled();
    const config = await fetchLlmConfig();
    expect(config.provider).toBe('gemini');
    expect(config.api_key).toBe('');

    const status = await fetchApiKeyStatus();
    const openai = status.providers.find((p) => p.provider === 'openai');
    const google = status.providers.find((p) => p.provider === 'google');
    expect(openai).toMatchObject({ configured: true, masked_key: '••••-one' });
    expect(google?.configured).toBe(true);
    expect(status.providers.find((p) => p.provider === 'groq')?.configured).toBe(false);

    await deleteApiKey('openai');
    expect(getGuestApiKey('openai')).toBeNull();
    await clearAllApiKeys();
    expect(getGuestApiKey('gemini')).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('refuses to move a saved key to a new endpoint without re-entering it', async () => {
    await updateLlmConfig({
      provider: 'openai',
      model: 'gpt-4o',
      api_key: 'sk-one',
      api_base: 'https://api.openai.com/v1',
    });
    await expect(
      updateLlmConfig({ provider: 'openai', api_base: 'https://elsewhere.example/v1' })
    ).rejects.toMatchObject({ code: 'api_key_required_for_endpoint' });
    // Re-entering the key allows the move.
    await updateLlmConfig({
      provider: 'openai',
      api_key: 'sk-one',
      api_base: 'https://elsewhere.example/v1',
    });
    expect((await fetchLlmConfig()).api_base).toBe('https://elsewhere.example/v1');
  });

  it('testLlmConnection posts to /guest/llm-test with the key only in headers', async () => {
    configureBrowserKey();
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ healthy: true, provider: 'openai', model: 'gpt-4o' }), {
        status: 200,
      })
    );
    const result = await testLlmConnection({
      provider: 'openai',
      model: 'gpt-4o-mini',
      api_key: 'sk-typed',
      api_base: null,
      reasoning_effort: '',
    });
    expect(result.healthy).toBe(true);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/guest/llm-test');
    expect(lastHeaders()[BYOK_HEADERS.apiKey]).toBe('sk-typed');
    expect(lastHeaders()[BYOK_HEADERS.model]).toBe('gpt-4o-mini');
    expect(String(lastInit().body)).not.toContain('sk-typed');
    expect(String(lastInit().body)).not.toContain('sk-browser');
  });
});

describe('guest API helpers', () => {
  it('parse-resume uploads a file and normalizes the envelope', async () => {
    configureBrowserKey();
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          resume_data: { personalInfo: { name: 'Asha' } },
          raw_text: 'Asha …',
          title: 'Asha Verma',
        }),
        { status: 200 }
      )
    );
    const file = new File(['%PDF'], 'asha.pdf', { type: 'application/pdf' });
    const parsed = await guestParseResume(file);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/guest/parse-resume');
    expect(lastInit().body).toBeInstanceOf(FormData);
    expect(lastHeaders()[BYOK_HEADERS.apiKey]).toBe('sk-browser');
    expect(parsed.data).toEqual({ personalInfo: { name: 'Asha' } });
    expect(parsed.title).toBe('Asha Verma');
  });

  it('tailor and ats send resume_data + job_description in the body', async () => {
    configureBrowserKey();
    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            resume_data: { summary: 'New' },
            ats_score: { overall_score: 88, missing_keywords: [] },
            job_keywords: { required: ['React'] },
          }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ ats_score: { overall_score: 91 }, keyword_match_percentage: 91 }),
          { status: 200 }
        )
      );

    const tailored = await guestTailor({
      resumeData: { summary: 'Old' },
      jobDescription: 'React role',
    });
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/guest/tailor');
    expect(JSON.parse(String(lastInit().body))).toEqual({
      resume_data: { summary: 'Old' },
      job_description: 'React role',
    });
    expect(tailored.data).toEqual({ summary: 'New' });
    expect(tailored.atsScore).toBe(88);
    expect(tailored.keywords).toEqual(['React']);

    const ats = await guestAts({ resumeData: { summary: 'New' }, jobDescription: 'React role' });
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/guest/ats');
    expect(ats.score).toBe(91);
  });

  it('pdf returns a Blob from raw bytes and from base64 JSON', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response('%PDF-1.4 fake', {
        status: 200,
        headers: { 'content-type': 'application/pdf' },
      })
    );
    const blob = await guestPdf({ resumeData: { summary: 'x' } });
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/guest/pdf');
    expect(blob.type).toBe('application/pdf');
    expect(await blob.text()).toContain('%PDF');

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ pdf_base64: btoa('%PDF-json') }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );
    const fromJson = await guestPdf({ resumeData: { summary: 'x' } });
    expect(await fromJson.text()).toBe('%PDF-json');
  });

  it('surfaces the backend detail on failure', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Add your API key in Settings.' }), { status: 401 })
    );
    await expect(guestTailor({ resumeData: {}, jobDescription: 'JD' })).rejects.toThrow(
      'Add your API key in Settings.'
    );
  });
});
