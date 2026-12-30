// Praveen Kumar Jayswal
/**
 * Guest-mode browser storage.
 *
 * Everything a guest user owns lives in their own browser: the BYOK LLM
 * configuration (including API keys, one per provider), parsed master
 * resumes, and tailored resumes. Nothing here is sent to or saved on the
 * server; the API client attaches the LLM configuration as request headers
 * (see `byokHeaders`) so the backend can use the key for that one request
 * and forget it.
 *
 * The persisted shape is plain JSON — no Blob/File/Date/function values — so
 * the same envelope is safe in localStorage (the synchronous primary store)
 * and in IndexedDB (the optional async mirror at the bottom of this file).
 * Values are JSON round-tripped on the way in, which drops anything that is
 * not JSON-safe instead of persisting a shape that cannot be read back.
 */

export const GUEST_STORAGE_KEY = 'aurora:guest:v1';
export const GUEST_STATE_VERSION = 1;

/** Header names the backend reads the per-request BYOK configuration from. */
export const BYOK_HEADERS = {
  provider: 'X-Aurora-LLM-Provider',
  model: 'X-Aurora-LLM-Model',
  apiKey: 'X-Aurora-LLM-Api-Key',
  apiBase: 'X-Aurora-LLM-Api-Base',
  reasoningEffort: 'X-Aurora-LLM-Reasoning-Effort',
} as const;

/** The active LLM configuration. The key itself lives in `api_keys`. */
export interface GuestLlmConfig {
  provider: string;
  model: string;
  api_base: string | null;
  reasoning_effort: string | null;
}

export interface GuestResume {
  id: string;
  title: string;
  /** Parsed resume data, exactly as the guest parse endpoint returned it. */
  data: unknown;
  raw_text?: string;
  created_at: string;
  updated_at: string;
}

export interface GuestTailoredResume {
  id: string;
  /** Local id of the master resume this was tailored from, if known. */
  resume_id: string | null;
  title: string;
  job_description?: string;
  data: unknown;
  ats_score?: number | null;
  created_at: string;
  updated_at: string;
}

export interface GuestState {
  version: typeof GUEST_STATE_VERSION;
  llm: GuestLlmConfig | null;
  /** API keys by key-store provider name (gemini keys sit under `google`). */
  api_keys: Record<string, string>;
  resumes: GuestResume[];
  tailored: GuestTailoredResume[];
}

export class GuestStorageError extends Error {
  readonly code: 'unavailable' | 'quota' | 'invalid_import';

  constructor(message: string, code: GuestStorageError['code']) {
    super(message);
    this.name = 'GuestStorageError';
    this.code = code;
  }
}

function emptyState(): GuestState {
  return { version: GUEST_STATE_VERSION, llm: null, api_keys: {}, resumes: [], tailored: [] };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

/**
 * JSON round-trip: the value that comes back is guaranteed storable in
 * localStorage and IndexedDB alike. Throws on circular structures/BigInt,
 * which callers surface instead of silently persisting a broken envelope.
 */
export function toJsonSafe<T>(value: T): T {
  if (value === undefined) return value;
  return JSON.parse(JSON.stringify(value)) as T;
}

function cleanString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function cleanNullableString(value: unknown): string | null {
  const cleaned = cleanString(value);
  return cleaned || null;
}

function normalizeLlm(value: unknown): GuestLlmConfig | null {
  if (!isRecord(value)) return null;
  const provider = cleanString(value.provider);
  if (!provider) return null;
  return {
    provider,
    model: cleanString(value.model),
    api_base: cleanNullableString(value.api_base),
    reasoning_effort: cleanNullableString(value.reasoning_effort),
  };
}

function normalizeApiKeys(value: unknown): Record<string, string> {
  if (!isRecord(value)) return {};
  const keys: Record<string, string> = {};
  for (const [provider, key] of Object.entries(value)) {
    const cleaned = cleanString(key);
    if (provider.trim() && cleaned) keys[provider.trim()] = cleaned;
  }
  return keys;
}

function normalizeResume(value: unknown): GuestResume | null {
  if (!isRecord(value) || !cleanString(value.id) || !('data' in value)) return null;
  const now = new Date().toISOString();
  return {
    id: cleanString(value.id),
    title: cleanString(value.title) || 'Untitled resume',
    data: toJsonSafe(value.data),
    ...(typeof value.raw_text === 'string' ? { raw_text: value.raw_text } : {}),
    created_at: cleanString(value.created_at) || now,
    updated_at: cleanString(value.updated_at) || now,
  };
}

function normalizeTailored(value: unknown): GuestTailoredResume | null {
  if (!isRecord(value) || !cleanString(value.id) || !('data' in value)) return null;
  const now = new Date().toISOString();
  return {
    id: cleanString(value.id),
    resume_id: cleanNullableString(value.resume_id),
    title: cleanString(value.title) || 'Tailored resume',
    ...(typeof value.job_description === 'string'
      ? { job_description: value.job_description }
      : {}),
    data: toJsonSafe(value.data),
    ats_score: typeof value.ats_score === 'number' ? value.ats_score : null,
    created_at: cleanString(value.created_at) || now,
    updated_at: cleanString(value.updated_at) || now,
  };
}

/** Coerce unknown parsed JSON into a valid state; junk fields are dropped. */
export function normalizeGuestState(value: unknown): GuestState {
  if (!isRecord(value)) return emptyState();
  const resumes = Array.isArray(value.resumes)
    ? value.resumes.map(normalizeResume).filter((r): r is GuestResume => r !== null)
    : [];
  const tailored = Array.isArray(value.tailored)
    ? value.tailored.map(normalizeTailored).filter((r): r is GuestTailoredResume => r !== null)
    : [];
  return {
    version: GUEST_STATE_VERSION,
    llm: normalizeLlm(value.llm),
    api_keys: normalizeApiKeys(value.api_keys),
    resumes,
    tailored,
  };
}

// ---------------------------------------------------------------------------
// Storage backend: localStorage, with an in-memory fallback for browser
// contexts where localStorage throws (private mode, enterprise policy).
// On the server there is no browser storage: reads are empty and writes
// fail loudly rather than leaking one request's key into another's.
// ---------------------------------------------------------------------------

let memoryFallback: string | null = null;
let memoryFallbackActive = false;

function browserStorage(): Storage | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

export function readGuestState(): GuestState {
  const storage = browserStorage();
  let raw: string | null = null;
  if (storage) {
    try {
      raw = storage.getItem(GUEST_STORAGE_KEY);
    } catch {
      raw = memoryFallback;
    }
  } else if (typeof window !== 'undefined') {
    raw = memoryFallback;
  }
  if (!raw) return emptyState();
  try {
    return normalizeGuestState(JSON.parse(raw));
  } catch {
    // Corrupt envelope: start clean rather than breaking every guest page.
    return emptyState();
  }
}

export function writeGuestState(state: GuestState): GuestState {
  if (typeof window === 'undefined') {
    throw new GuestStorageError('Guest data can only be saved in the browser.', 'unavailable');
  }
  const normalized = normalizeGuestState(toJsonSafe(state));
  const raw = JSON.stringify(normalized);
  const storage = browserStorage();
  if (!storage) {
    memoryFallback = raw;
    memoryFallbackActive = true;
    return normalized;
  }
  try {
    storage.setItem(GUEST_STORAGE_KEY, raw);
    memoryFallback = null;
    memoryFallbackActive = false;
  } catch (error) {
    const quota =
      error instanceof Error &&
      (error.name === 'QuotaExceededError' || /quota/i.test(error.message));
    if (quota) {
      throw new GuestStorageError(
        'Browser storage is full. Export your guest data, then delete old resumes.',
        'quota'
      );
    }
    // Storage exists but refuses writes: keep the session usable in memory.
    memoryFallback = raw;
    memoryFallbackActive = true;
  }
  return normalized;
}

/** True when guest data is only in memory and will not survive a reload. */
export function isGuestStorageEphemeral(): boolean {
  return memoryFallbackActive || (typeof window !== 'undefined' && !browserStorage());
}

function mutate(fn: (state: GuestState) => void): GuestState {
  const state = readGuestState();
  fn(state);
  return writeGuestState(state);
}

export function clearGuestData(): void {
  memoryFallback = null;
  memoryFallbackActive = false;
  const storage = browserStorage();
  try {
    storage?.removeItem(GUEST_STORAGE_KEY);
  } catch {
    // Nothing else to clear; the in-memory copy above is already gone.
  }
}

// ---------------------------------------------------------------------------
// LLM configuration and per-provider keys
// ---------------------------------------------------------------------------

/** Key-store name for an LLM provider; mirrors the backend's provider map. */
export function guestKeyProvider(provider: string): string {
  return provider === 'gemini' ? 'google' : provider;
}

export function getGuestLlmConfig(): GuestLlmConfig | null {
  return readGuestState().llm;
}

export function saveGuestLlmConfig(config: GuestLlmConfig): GuestLlmConfig {
  const normalized = normalizeLlm(config);
  if (!normalized) {
    throw new GuestStorageError('An LLM provider is required.', 'invalid_import');
  }
  mutate((state) => {
    state.llm = normalized;
  });
  return normalized;
}

export function getGuestApiKeys(): Record<string, string> {
  return { ...readGuestState().api_keys };
}

/** The saved key for an LLM provider (or key-store provider), if any. */
export function getGuestApiKey(provider: string): string | null {
  const keys = readGuestState().api_keys;
  return keys[guestKeyProvider(provider)] ?? keys[provider] ?? null;
}

export function setGuestApiKey(provider: string, apiKey: string): void {
  const name = guestKeyProvider(provider.trim());
  const key = apiKey.trim();
  if (!name) return;
  mutate((state) => {
    if (key) state.api_keys[name] = key;
    else delete state.api_keys[name];
  });
}

export function deleteGuestApiKey(provider: string): void {
  setGuestApiKey(provider, '');
}

export function clearGuestApiKeys(): void {
  mutate((state) => {
    state.api_keys = {};
  });
}

// ---------------------------------------------------------------------------
// Resumes and tailored resumes (CRUD)
// ---------------------------------------------------------------------------

function newId(prefix: string): string {
  const random =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  return `${prefix}-${random}`;
}

export function listGuestResumes(): GuestResume[] {
  return [...readGuestState().resumes].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
}

export function getGuestResume(id: string): GuestResume | null {
  return readGuestState().resumes.find((r) => r.id === id) ?? null;
}

export function createGuestResume(input: {
  title?: string;
  data: unknown;
  raw_text?: string;
}): GuestResume {
  const now = new Date().toISOString();
  const resume: GuestResume = {
    id: newId('guest-resume'),
    title: input.title?.trim() || 'Untitled resume',
    data: toJsonSafe(input.data),
    ...(input.raw_text !== undefined ? { raw_text: input.raw_text } : {}),
    created_at: now,
    updated_at: now,
  };
  mutate((state) => {
    state.resumes = [resume, ...state.resumes];
  });
  return resume;
}

export function updateGuestResume(
  id: string,
  patch: Partial<Pick<GuestResume, 'title' | 'data' | 'raw_text'>>
): GuestResume | null {
  let updated: GuestResume | null = null;
  mutate((state) => {
    state.resumes = state.resumes.map((resume) => {
      if (resume.id !== id) return resume;
      updated = {
        ...resume,
        ...(patch.title !== undefined ? { title: patch.title.trim() || resume.title } : {}),
        ...(patch.data !== undefined ? { data: toJsonSafe(patch.data) } : {}),
        ...(patch.raw_text !== undefined ? { raw_text: patch.raw_text } : {}),
        updated_at: new Date().toISOString(),
      };
      return updated;
    });
  });
  return updated;
}

export function deleteGuestResume(id: string): boolean {
  let removed = false;
  mutate((state) => {
    const before = state.resumes.length;
    state.resumes = state.resumes.filter((r) => r.id !== id);
    removed = state.resumes.length !== before;
  });
  return removed;
}

export function listGuestTailored(): GuestTailoredResume[] {
  return [...readGuestState().tailored].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
}

export function getGuestTailored(id: string): GuestTailoredResume | null {
  return readGuestState().tailored.find((r) => r.id === id) ?? null;
}

export function createGuestTailored(input: {
  resume_id?: string | null;
  title?: string;
  job_description?: string;
  data: unknown;
  ats_score?: number | null;
}): GuestTailoredResume {
  const now = new Date().toISOString();
  const tailored: GuestTailoredResume = {
    id: newId('guest-tailored'),
    resume_id: input.resume_id ?? null,
    title: input.title?.trim() || 'Tailored resume',
    ...(input.job_description !== undefined ? { job_description: input.job_description } : {}),
    data: toJsonSafe(input.data),
    ats_score: input.ats_score ?? null,
    created_at: now,
    updated_at: now,
  };
  mutate((state) => {
    state.tailored = [tailored, ...state.tailored];
  });
  return tailored;
}

export function updateGuestTailored(
  id: string,
  patch: Partial<Pick<GuestTailoredResume, 'title' | 'data' | 'ats_score' | 'job_description'>>
): GuestTailoredResume | null {
  let updated: GuestTailoredResume | null = null;
  mutate((state) => {
    state.tailored = state.tailored.map((item) => {
      if (item.id !== id) return item;
      updated = {
        ...item,
        ...(patch.title !== undefined ? { title: patch.title.trim() || item.title } : {}),
        ...(patch.data !== undefined ? { data: toJsonSafe(patch.data) } : {}),
        ...(patch.ats_score !== undefined ? { ats_score: patch.ats_score } : {}),
        ...(patch.job_description !== undefined ? { job_description: patch.job_description } : {}),
        updated_at: new Date().toISOString(),
      };
      return updated;
    });
  });
  return updated;
}

export function deleteGuestTailored(id: string): boolean {
  let removed = false;
  mutate((state) => {
    const before = state.tailored.length;
    state.tailored = state.tailored.filter((r) => r.id !== id);
    removed = state.tailored.length !== before;
  });
  return removed;
}

// ---------------------------------------------------------------------------
// Export / import
// ---------------------------------------------------------------------------

export interface GuestExport {
  app: 'aurora-guest';
  version: typeof GUEST_STATE_VERSION;
  exported_at: string;
  llm: GuestLlmConfig | null;
  /** Present only when the export was explicitly asked to include secrets. */
  api_keys?: Record<string, string>;
  resumes: GuestResume[];
  tailored: GuestTailoredResume[];
}

/**
 * Serialize guest data for download/backup. API keys are excluded unless
 * `includeApiKeys` is set — an exported file should not leak secrets by
 * default.
 */
export function exportGuestData(options?: { includeApiKeys?: boolean }): string {
  const state = readGuestState();
  const payload: GuestExport = {
    app: 'aurora-guest',
    version: GUEST_STATE_VERSION,
    exported_at: new Date().toISOString(),
    llm: state.llm,
    ...(options?.includeApiKeys ? { api_keys: state.api_keys } : {}),
    resumes: state.resumes,
    tailored: state.tailored,
  };
  return JSON.stringify(payload, null, 2);
}

/**
 * Import an export produced by `exportGuestData` (or a raw guest state).
 * `merge` (default) keeps existing entries and adds/overwrites by id;
 * `replace` swaps the whole envelope. Imported keys only land when the
 * file carries them.
 */
export function importGuestData(
  json: string,
  options?: { mode?: 'merge' | 'replace' }
): GuestState {
  let parsed: unknown;
  try {
    parsed = JSON.parse(json);
  } catch {
    throw new GuestStorageError('That file is not valid JSON.', 'invalid_import');
  }
  if (
    !isRecord(parsed) ||
    (!('resumes' in parsed) && !('llm' in parsed) && !('tailored' in parsed))
  ) {
    throw new GuestStorageError('That file is not an AURORA guest export.', 'invalid_import');
  }
  const incoming = normalizeGuestState(parsed);
  if (options?.mode === 'replace') {
    return writeGuestState(incoming);
  }
  return mutate((state) => {
    if (incoming.llm) state.llm = incoming.llm;
    state.api_keys = { ...state.api_keys, ...incoming.api_keys };
    const byId = <T extends { id: string }>(existing: T[], added: T[]): T[] => {
      const map = new Map(existing.map((item) => [item.id, item]));
      for (const item of added) map.set(item.id, item);
      return [...map.values()];
    };
    state.resumes = byId(state.resumes, incoming.resumes);
    state.tailored = byId(state.tailored, incoming.tailored);
  });
}

// ---------------------------------------------------------------------------
// BYOK headers
// ---------------------------------------------------------------------------

function headerValue(value: string | null | undefined): string | null {
  if (!value) return null;
  // Header values must never carry CR/LF (response-splitting) or padding.
  const cleaned = value.replace(/[\r\n]+/g, ' ').trim();
  return cleaned || null;
}

export interface ByokConfigOverride extends Partial<GuestLlmConfig> {
  api_key?: string | null;
}

/**
 * Headers carrying the BYOK configuration for one request. With no override
 * they come from browser storage; an override (the settings page testing
 * unsaved values) wins field by field, falling back to the stored key for
 * the effective provider when the override has none.
 */
export function byokHeaders(override?: ByokConfigOverride): Record<string, string> {
  const state = readGuestState();
  const stored = state.llm;
  const provider = headerValue(override?.provider ?? stored?.provider);
  if (!provider) return {};

  const model = headerValue(override?.model ?? stored?.model);
  const apiBase = headerValue(
    override && 'api_base' in override ? override.api_base : stored?.api_base
  );
  const reasoning = headerValue(
    override && 'reasoning_effort' in override
      ? override.reasoning_effort
      : stored?.reasoning_effort
  );
  const apiKey = headerValue(
    override?.api_key ??
      state.api_keys[guestKeyProvider(provider)] ??
      state.api_keys[provider] ??
      null
  );

  const headers: Record<string, string> = { [BYOK_HEADERS.provider]: provider };
  if (model) headers[BYOK_HEADERS.model] = model;
  if (apiKey) headers[BYOK_HEADERS.apiKey] = apiKey;
  if (apiBase) headers[BYOK_HEADERS.apiBase] = apiBase;
  if (reasoning) headers[BYOK_HEADERS.reasoningEffort] = reasoning;
  return headers;
}

/** True when a provider is configured in the browser (key or local model). */
export function hasGuestLlmConfig(): boolean {
  return Boolean(readGuestState().llm?.provider);
}

// ---------------------------------------------------------------------------
// Optional IndexedDB mirror. The envelope is plain JSON, so it can live in
// IndexedDB unchanged; these helpers copy it there and back for browsers
// where localStorage quota is the binding constraint. They resolve to
// false/null where IndexedDB is unavailable instead of throwing.
// ---------------------------------------------------------------------------

const IDB_NAME = 'aurora-guest';
const IDB_STORE = 'state';
const IDB_KEY = 'guest-v1';

function openGuestDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null);
  return new Promise((resolve) => {
    const request = indexedDB.open(IDB_NAME, 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore(IDB_STORE);
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => resolve(null);
  });
}

export async function mirrorGuestStateToIndexedDb(): Promise<boolean> {
  const db = await openGuestDb();
  if (!db) return false;
  return new Promise((resolve) => {
    const tx = db.transaction(IDB_STORE, 'readwrite');
    tx.objectStore(IDB_STORE).put(toJsonSafe(readGuestState()), IDB_KEY);
    tx.oncomplete = () => {
      db.close();
      resolve(true);
    };
    tx.onerror = () => {
      db.close();
      resolve(false);
    };
  });
}

export async function restoreGuestStateFromIndexedDb(): Promise<GuestState | null> {
  const db = await openGuestDb();
  if (!db) return null;
  const stored = await new Promise<unknown>((resolve) => {
    const tx = db.transaction(IDB_STORE, 'readonly');
    const request = tx.objectStore(IDB_STORE).get(IDB_KEY);
    request.onsuccess = () => resolve(request.result ?? null);
    request.onerror = () => resolve(null);
  });
  db.close();
  if (!stored) return null;
  return writeGuestState(normalizeGuestState(stored));
}
