// Praveen Kumar Jayswal
import { beforeEach, describe, expect, it } from 'vitest';
import {
  BYOK_HEADERS,
  GUEST_STORAGE_KEY,
  GuestStorageError,
  byokHeaders,
  clearGuestApiKeys,
  clearGuestData,
  createGuestResume,
  createGuestTailored,
  deleteGuestApiKey,
  deleteGuestResume,
  deleteGuestTailored,
  exportGuestData,
  getGuestApiKey,
  getGuestLlmConfig,
  getGuestResume,
  importGuestData,
  listGuestResumes,
  listGuestTailored,
  readGuestState,
  saveGuestLlmConfig,
  setGuestApiKey,
  updateGuestResume,
  updateGuestTailored,
} from '@/lib/guest-storage';

const resumeData = { personalInfo: { name: 'Asha Verma' }, summary: 'Engineer' };

beforeEach(() => {
  localStorage.clear();
  clearGuestData();
});

describe('guest storage: LLM config and keys', () => {
  it('round-trips the active config and per-provider keys', () => {
    saveGuestLlmConfig({
      provider: 'gemini',
      model: 'gemini-3-flash-preview',
      api_base: null,
      reasoning_effort: 'low',
    });
    setGuestApiKey('gemini', 'key-gemini');
    setGuestApiKey('openai', 'key-openai');

    expect(getGuestLlmConfig()).toEqual({
      provider: 'gemini',
      model: 'gemini-3-flash-preview',
      api_base: null,
      reasoning_effort: 'low',
    });
    // Gemini keys sit under the key-store name, like the old server store.
    expect(getGuestApiKey('gemini')).toBe('key-gemini');
    expect(getGuestApiKey('google')).toBe('key-gemini');
    expect(readGuestState().api_keys).toEqual({ google: 'key-gemini', openai: 'key-openai' });

    deleteGuestApiKey('gemini');
    expect(getGuestApiKey('gemini')).toBeNull();
    expect(getGuestApiKey('openai')).toBe('key-openai');

    clearGuestApiKeys();
    expect(readGuestState().api_keys).toEqual({});
    // Clearing keys keeps the (non-secret) config.
    expect(getGuestLlmConfig()?.provider).toBe('gemini');
  });

  it('starts clean on a corrupt envelope instead of throwing', () => {
    localStorage.setItem(GUEST_STORAGE_KEY, '{not json');
    expect(readGuestState()).toEqual({
      version: 1,
      llm: null,
      api_keys: {},
      resumes: [],
      tailored: [],
    });
  });

  it('drops junk fields from a hand-edited envelope', () => {
    localStorage.setItem(
      GUEST_STORAGE_KEY,
      JSON.stringify({
        version: 99,
        llm: { provider: ' openai ', model: ' gpt-4o ', api_base: '', reasoning_effort: null },
        api_keys: { openai: ' k ', empty: '', bad: 42 },
        resumes: [{ id: 'r1', title: 'Mine', data: resumeData }, { nope: true }],
        tailored: 'junk',
      })
    );
    const state = readGuestState();
    expect(state.llm).toEqual({
      provider: 'openai',
      model: 'gpt-4o',
      api_base: null,
      reasoning_effort: null,
    });
    expect(state.api_keys).toEqual({ openai: 'k' });
    expect(state.resumes).toHaveLength(1);
    expect(state.tailored).toEqual([]);
  });
});

describe('guest storage: resume CRUD', () => {
  it('creates, reads, updates, lists and deletes resumes and tailored copies', () => {
    const resume = createGuestResume({ title: 'Master', data: resumeData, raw_text: 'raw' });
    expect(getGuestResume(resume.id)?.title).toBe('Master');
    expect(listGuestResumes().map((r) => r.id)).toEqual([resume.id]);

    const updated = updateGuestResume(resume.id, { title: 'Master v2' });
    expect(updated?.title).toBe('Master v2');
    expect(updated?.data).toEqual(resumeData);
    expect(updateGuestResume('missing', { title: 'x' })).toBeNull();

    const tailored = createGuestTailored({
      resume_id: resume.id,
      title: 'For Acme',
      job_description: 'JD',
      data: { ...resumeData, summary: 'Tailored' },
      ats_score: 82,
    });
    expect(listGuestTailored()[0].id).toBe(tailored.id);
    expect(updateGuestTailored(tailored.id, { ats_score: 90 })?.ats_score).toBe(90);

    expect(deleteGuestTailored(tailored.id)).toBe(true);
    expect(deleteGuestTailored(tailored.id)).toBe(false);
    expect(deleteGuestResume(resume.id)).toBe(true);
    expect(listGuestResumes()).toEqual([]);
  });

  it('stores only JSON-safe data (functions and undefined are dropped)', () => {
    const resume = createGuestResume({
      title: 'Safe',
      data: { name: 'A', when: new Date('2026-01-01T00:00:00Z'), fn: () => 1, missing: undefined },
    });
    const stored = getGuestResume(resume.id)?.data as Record<string, unknown>;
    expect(stored).toEqual({ name: 'A', when: '2026-01-01T00:00:00.000Z' });
    // And what is in localStorage parses back to the same envelope.
    expect(JSON.parse(localStorage.getItem(GUEST_STORAGE_KEY) ?? '{}').resumes).toHaveLength(1);
  });
});

describe('guest storage: export / import', () => {
  it('exports without API keys by default and imports merged by id', () => {
    saveGuestLlmConfig({
      provider: 'openai',
      model: 'gpt-4o',
      api_base: null,
      reasoning_effort: null,
    });
    setGuestApiKey('openai', 'sk-secret');
    const resume = createGuestResume({ title: 'Master', data: resumeData });

    const exported = exportGuestData();
    expect(exported).not.toContain('sk-secret');
    expect(exportGuestData({ includeApiKeys: true })).toContain('sk-secret');

    clearGuestData();
    expect(listGuestResumes()).toEqual([]);
    importGuestData(exported);
    expect(getGuestResume(resume.id)?.title).toBe('Master');
    expect(getGuestLlmConfig()?.model).toBe('gpt-4o');
    expect(getGuestApiKey('openai')).toBeNull();

    // Merging the same export again does not duplicate entries.
    importGuestData(exported);
    expect(listGuestResumes()).toHaveLength(1);
  });

  it('replace mode swaps the whole envelope', () => {
    createGuestResume({ title: 'Old', data: resumeData });
    const other = JSON.stringify({
      app: 'aurora-guest',
      version: 1,
      llm: null,
      resumes: [{ id: 'r-new', title: 'New', data: resumeData }],
      tailored: [],
    });
    importGuestData(other, { mode: 'replace' });
    expect(listGuestResumes().map((r) => r.title)).toEqual(['New']);
  });

  it('rejects files that are not guest exports', () => {
    expect(() => importGuestData('not json')).toThrow(GuestStorageError);
    expect(() => importGuestData('{"hello":1}')).toThrow(GuestStorageError);
  });
});

describe('byokHeaders', () => {
  it('is empty when nothing is configured', () => {
    expect(byokHeaders()).toEqual({});
  });

  it('carries provider, model, key, base URL and reasoning effort', () => {
    saveGuestLlmConfig({
      provider: 'openai_compatible',
      model: 'custom-model',
      api_base: 'http://localhost:8080/v1',
      reasoning_effort: 'medium',
    });
    setGuestApiKey('openai_compatible', 'sk-local');
    expect(byokHeaders()).toEqual({
      [BYOK_HEADERS.provider]: 'openai_compatible',
      [BYOK_HEADERS.model]: 'custom-model',
      [BYOK_HEADERS.apiKey]: 'sk-local',
      [BYOK_HEADERS.apiBase]: 'http://localhost:8080/v1',
      [BYOK_HEADERS.reasoningEffort]: 'medium',
    });
  });

  it('lets an override win field by field, falling back to the stored key', () => {
    saveGuestLlmConfig({
      provider: 'openai',
      model: 'gpt-4o',
      api_base: null,
      reasoning_effort: null,
    });
    setGuestApiKey('openai', 'sk-stored');

    const headers = byokHeaders({ model: 'gpt-4o-mini', api_base: null });
    expect(headers[BYOK_HEADERS.provider]).toBe('openai');
    expect(headers[BYOK_HEADERS.model]).toBe('gpt-4o-mini');
    expect(headers[BYOK_HEADERS.apiKey]).toBe('sk-stored');
    expect(headers[BYOK_HEADERS.apiBase]).toBeUndefined();

    const withKey = byokHeaders({ provider: 'anthropic', api_key: 'sk-typed' });
    expect(withKey[BYOK_HEADERS.provider]).toBe('anthropic');
    expect(withKey[BYOK_HEADERS.apiKey]).toBe('sk-typed');
  });

  it('strips CR/LF from header values', () => {
    saveGuestLlmConfig({
      provider: 'openai',
      model: 'gpt-4o\r\nX-Injected: 1',
      api_base: null,
      reasoning_effort: null,
    });
    const headers = byokHeaders();
    expect(headers[BYOK_HEADERS.model]).not.toContain('\r');
    expect(headers[BYOK_HEADERS.model]).not.toContain('\n');
  });
});
