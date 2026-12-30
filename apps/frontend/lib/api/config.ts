// Praveen Kumar Jayswal
import { apiFetch, apiError, setRequestTimeoutSeconds } from './client';
import { guestLlmTest } from './guest';
import {
  clearGuestApiKeys,
  clearGuestData,
  deleteGuestApiKey,
  getGuestApiKey,
  getGuestApiKeys,
  getGuestLlmConfig,
  guestKeyProvider,
  hasGuestLlmConfig,
  saveGuestLlmConfig,
  setGuestApiKey,
  type GuestLlmConfig,
} from '../guest-storage';

// Supported LLM providers
export type LLMProvider =
  | 'openai'
  | 'openai_compatible'
  | 'azure_foundry'
  | 'anthropic'
  | 'openrouter'
  | 'gemini'
  | 'deepseek'
  | 'groq'
  | 'ollama'
  | 'claude_cli'
  | 'chatgpt'
  | 'agent';

// Reasoning-effort levels supported by LiteLLM. `null` (or absent) means
// "do not send the parameter" — the default for max compatibility.
export type ReasoningEffort = 'minimal' | 'low' | 'medium' | 'high';

export interface LLMConfig {
  provider: LLMProvider;
  model: string;
  api_key: string;
  api_base: string | null;
  reasoning_effort: ReasoningEffort | null;
}

export interface LLMConfigUpdate {
  provider?: LLMProvider;
  model?: string;
  api_key?: string;
  api_base?: string | null;
  // Pass '' (empty string) to clear; null is ignored by the server.
  reasoning_effort?: ReasoningEffort | '' | null;
}

export interface DatabaseStats {
  total_resumes: number;
  total_jobs: number;
  total_improvements: number;
  has_master_resume: boolean;
  /** False when the stats query failed and the counts are placeholders, not zeros. */
  available?: boolean;
}

export interface SystemStatus {
  status: 'ready' | 'setup_required';
  llm_configured: boolean;
  llm_healthy: boolean;
  /** The user's coding agent does the AI work; the app makes no model calls. */
  agent_mode?: boolean;
  has_master_resume: boolean;
  database_stats: DatabaseStats;
  /** How long the server lets one AI operation run with the configured model. */
  request_timeout_seconds?: number;
}

export interface LLMHealthCheck {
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

// Guest mode: the LLM configuration and API keys live only in this browser
// (lib/guest-storage.ts). These functions keep their old signatures so the
// settings page is unchanged, but nothing is read from or saved to the
// server; `apiFetch` carries the config as BYOK headers per request.

function toLlmConfig(stored: GuestLlmConfig | null): LLMConfig {
  if (!stored) {
    return {
      provider: 'openai',
      model: PROVIDER_INFO.openai.defaultModel,
      // Keys are never handed back to the UI; presence shows via key status.
      api_key: '',
      api_base: null,
      reasoning_effort: null,
    };
  }
  return {
    provider: stored.provider as LLMProvider,
    model: stored.model,
    api_key: '',
    api_base: stored.api_base,
    reasoning_effort: (stored.reasoning_effort as ReasoningEffort | null) ?? null,
  };
}

// Fetch full LLM configuration (from browser storage)
export async function fetchLlmConfig(): Promise<LLMConfig> {
  return toLlmConfig(getGuestLlmConfig());
}

// Update LLM configuration (saved to browser storage only)
export async function updateLlmConfig(config: LLMConfigUpdate): Promise<LLMConfig> {
  const stored = getGuestLlmConfig();
  const provider = config.provider ?? (stored?.provider as LLMProvider | undefined) ?? 'openai';
  const apiBase =
    config.api_base !== undefined ? config.api_base?.trim() || null : (stored?.api_base ?? null);

  // Same structured errors the server used to return, so the settings page's
  // messages keep working: a provider that needs a Base URL must have one,
  // and a saved key must not silently follow the config to a new endpoint.
  if (PROVIDER_INFO[provider]?.requiresBaseUrl && !apiBase) {
    throw new LlmConfigError('A Base URL is required for this provider.', MISSING_BASE_URL);
  }
  const endpointChanged =
    stored !== null && stored.provider === provider && (stored.api_base ?? null) !== apiBase;
  if (endpointChanged && !config.api_key?.trim() && getGuestApiKey(provider)) {
    throw new LlmConfigError(
      'Enter the API key to use it with the new Base URL.',
      API_KEY_REQUIRED_FOR_ENDPOINT
    );
  }

  if (config.api_key?.trim()) {
    setGuestApiKey(provider, config.api_key);
  }
  const saved = saveGuestLlmConfig({
    provider,
    model: config.model?.trim() || stored?.model || PROVIDER_INFO[provider].defaultModel,
    api_base: apiBase,
    // '' clears; null/absent keeps the stored value (the old server contract).
    reasoning_effort:
      config.reasoning_effort === ''
        ? null
        : (config.reasoning_effort ?? stored?.reasoning_effort ?? null),
  });
  return toLlmConfig(saved);
}

/** Raised by updateLlmConfig; `code` is the server's structured error code, if any. */
export class LlmConfigError extends Error {
  code?: string;

  constructor(message: string, code?: string) {
    super(message);
    this.name = 'LlmConfigError';
    this.code = code;
  }
}

/** The server refuses to move a saved key to a new endpoint unless the key is sent too. */
export const API_KEY_REQUIRED_FOR_ENDPOINT = 'api_key_required_for_endpoint';
/** The provider needs a Base URL and none is saved. */
export const MISSING_BASE_URL = 'missing_base_url';

// Test LLM connection with optional config (for pre-save testing). The
// config — saved or unsaved — reaches the backend as BYOK headers on the
// guest endpoint; the key is never in the body and never saved server-side.
export async function testLlmConnection(config?: LLMConfigUpdate): Promise<LLMHealthCheck> {
  if (!config) return guestLlmTest();
  return guestLlmTest({
    ...(config.provider ? { provider: config.provider } : {}),
    ...(config.model ? { model: config.model } : {}),
    ...(config.api_key?.trim() ? { api_key: config.api_key.trim() } : {}),
    ...('api_base' in config ? { api_base: config.api_base ?? null } : {}),
    ...('reasoning_effort' in config ? { reasoning_effort: config.reasoning_effort || null } : {}),
  });
}

// Fetch system status
export async function fetchSystemStatus(): Promise<SystemStatus> {
  const res = await apiFetch('/status', { credentials: 'include' });

  if (!res.ok) throw await apiError(res, `Failed to fetch system status (status ${res.status}).`);

  const status: SystemStatus = await res.json();
  setRequestTimeoutSeconds(status.request_timeout_seconds);
  // Guest mode: a provider configured in this browser counts as configured,
  // even though the server (rightly) knows nothing about the key.
  if (hasGuestLlmConfig()) status.llm_configured = true;
  return status;
}

// Provider display names and default models
export const PROVIDER_INFO: Record<
  LLMProvider,
  {
    name: string;
    defaultModel: string;
    requiresKey: boolean;
    requiresBaseUrl?: boolean;
    /**
     * Base URL this provider owns. Used both to seed the field on switch-in
     * and to decide whether to clear it on switch-out, so a previous
     * provider's endpoint can't be persisted against the next one.
     */
    defaultBaseUrl?: string;
    /**
     * i18n key suffix under `settings.llmConfiguration.` for provider-specific
     * base-URL copy. The example URL stays a literal in baseUrlPlaceholder.
     */
    baseUrlI18nKey?: string;
    baseUrlPlaceholder?: string;
    /**
     * Served by a CLI installed on the machine running the backend. There is no
     * key, endpoint or reasoning effort to configure; the model is a CLI alias.
     */
    localCli?: boolean;
    /**
     * Signs in with ChatGPT (OAuth) instead of taking a key, endpoint or reasoning
     * effort; the settings page shows the connection panel for it.
     */
    chatgptSignIn?: boolean;
    /**
     * The user's coding agent does the AI work through the AURORA command.
     * There is no key, model, endpoint or reasoning effort to configure.
     */
    agentMode?: boolean;
  }
> = {
  openai: { name: 'OpenAI', defaultModel: 'gpt-6-luna', requiresKey: true },
  // OpenAI-compatible: llama.cpp, vLLM, LM Studio, and other servers that expose
  // the OpenAI Chat Completions API. Key is optional (most local servers don't
  // require auth); backend passes a sentinel when blank.
  openai_compatible: {
    name: 'OpenAI-Compatible (Local)',
    defaultModel: 'custom-model',
    requiresKey: false,
    defaultBaseUrl: 'http://localhost:8080/v1',
  },
  azure_foundry: {
    name: 'Azure AI Foundry',
    defaultModel: 'mistral-large-latest',
    requiresKey: true,
    requiresBaseUrl: true,
    baseUrlI18nKey: 'azure',
    baseUrlPlaceholder: 'https://<resource>.services.ai.azure.com/openai/v1/responses',
  },
  anthropic: { name: 'Anthropic', defaultModel: 'claude-haiku-4-5-20251001', requiresKey: true },
  openrouter: {
    name: 'OpenRouter',
    defaultModel: 'deepseek/deepseek-chat',
    requiresKey: true,
  },
  gemini: { name: 'Google Gemini', defaultModel: 'gemini-3-flash-preview', requiresKey: true },
  deepseek: { name: 'DeepSeek', defaultModel: 'deepseek-chat', requiresKey: true },
  groq: { name: 'Groq', defaultModel: 'llama-3.3-70b-versatile', requiresKey: true },
  ollama: {
    name: 'Ollama (Local)',
    defaultModel: 'gemma3:4b',
    requiresKey: false,
    defaultBaseUrl: 'http://localhost:11434',
  },
  // Runs the `claude` CLI already signed in on this machine. defaultModel is the
  // sentinel for Claude Code's own default model (no --model flag). The settings picker
  // shows a translated name (settings.llmConfiguration.claudeCliShortName); this is the
  // English fallback.
  claude_cli: {
    name: 'Claude subscription (via Claude Code)',
    defaultModel: 'claude_cli',
    requiresKey: false,
    localCli: true,
  },
  // OpenAI's official Sign in with ChatGPT for open-source apps (preview). The
  // backend holds the tokens. The model normally comes from the signed-in
  // account's catalog; defaultModel (the docs' example slug) is only the fallback.
  // The settings picker shows a translated name (settings.llmConfiguration.chatgptShortName).
  chatgpt: {
    name: 'ChatGPT plan (Sign in with ChatGPT)',
    defaultModel: 'gpt-6.1-sol',
    requiresKey: false,
    chatgptSignIn: true,
  },
  // No model of the app's own: defaultModel is only a placeholder the backend
  // stores. The settings picker shows a translated name (settings.llmConfiguration.agentShortName).
  agent: {
    name: 'Coding agent',
    defaultModel: 'agent',
    requiresKey: false,
    agentMode: true,
  },
};

// Feature configuration types
export interface FeatureConfig {
  enable_cover_letter: boolean;
  enable_outreach_message: boolean;
  enable_interview_prep: boolean;
}

export interface FeatureConfigUpdate {
  enable_cover_letter?: boolean;
  enable_outreach_message?: boolean;
  enable_interview_prep?: boolean;
}

// Fetch feature configuration
export async function fetchFeatureConfig(): Promise<FeatureConfig> {
  const res = await apiFetch('/config/features', { credentials: 'include' });

  if (!res.ok) throw await apiError(res, `Failed to load feature config (status ${res.status}).`);

  return res.json();
}

// Update feature configuration
export async function updateFeatureConfig(config: FeatureConfigUpdate): Promise<FeatureConfig> {
  const res = await apiFetch('/config/features', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(config),
  });

  if (!res.ok) throw await apiError(res, `Failed to update feature config (status ${res.status}).`);

  return res.json();
}

// Language configuration types
export type SupportedLanguage = 'en' | 'es' | 'zh' | 'ja' | 'pt' | 'fr' | 'ko' | 'ar';

export interface LanguageConfig {
  ui_language: SupportedLanguage;
  content_language: SupportedLanguage;
  supported_languages: SupportedLanguage[];
}

export interface LanguageConfigUpdate {
  ui_language?: SupportedLanguage;
  content_language?: SupportedLanguage;
}

// Fetch language configuration
export async function fetchLanguageConfig(): Promise<LanguageConfig> {
  const res = await apiFetch('/config/language', { credentials: 'include' });

  if (!res.ok) throw await apiError(res, `Failed to load language config (status ${res.status}).`);

  return res.json();
}

// Update language configuration
export async function updateLanguageConfig(update: LanguageConfigUpdate): Promise<LanguageConfig> {
  const res = await apiFetch('/config/language', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(update),
  });

  if (!res.ok)
    throw await apiError(res, `Failed to update language config (status ${res.status}).`);

  return res.json();
}

export interface PromptOption {
  id: string;
  label: string;
  description: string;
}

export interface PromptConfig {
  default_prompt_id: string;
  prompt_options: PromptOption[];
}

export interface PromptConfigUpdate {
  default_prompt_id?: string;
}

// Fetch prompt configuration
export async function fetchPromptConfig(): Promise<PromptConfig> {
  const res = await apiFetch('/config/prompts', { credentials: 'include' });

  if (!res.ok) throw await apiError(res, `Failed to load prompt config (status ${res.status}).`);

  return res.json();
}

// Update prompt configuration
export async function updatePromptConfig(update: PromptConfigUpdate): Promise<PromptConfig> {
  const res = await apiFetch('/config/prompts', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(update),
  });

  if (!res.ok) throw await apiError(res, `Failed to update prompt config (status ${res.status}).`);

  return res.json();
}

// Custom feature prompts (cover letter, cold outreach)
export interface FeaturePrompts {
  cover_letter_prompt: string;
  outreach_message_prompt: string;
  cover_letter_default: string;
  outreach_message_default: string;
}

export interface FeaturePromptsUpdate {
  cover_letter_prompt?: string;
  outreach_message_prompt?: string;
}

// 422 response shape when the user submits a prompt missing required
// placeholders. The backend lists each missing token so the UI can point
// users at exactly what's absent.
export interface FeaturePromptsValidationError {
  code: 'missing_placeholders';
  field: 'cover_letter_prompt' | 'outreach_message_prompt';
  missing: string[];
}

export class FeaturePromptsError extends Error {
  detail: FeaturePromptsValidationError;

  constructor(detail: FeaturePromptsValidationError) {
    super(`Invalid ${detail.field}: missing ${detail.missing.join(', ')}`);
    this.name = 'FeaturePromptsError';
    this.detail = detail;
  }
}

export async function fetchFeaturePrompts(): Promise<FeaturePrompts> {
  const res = await apiFetch('/config/feature-prompts', { credentials: 'include' });
  if (!res.ok) throw await apiError(res, `Failed to load feature prompts (status ${res.status}).`);
  return res.json();
}

export async function updateFeaturePrompts(update: FeaturePromptsUpdate): Promise<FeaturePrompts> {
  const res = await apiFetch('/config/feature-prompts', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(update),
  });

  if (!res.ok) {
    const error = await apiError(res, `Failed to update feature prompts (status ${res.status}).`);
    // A prompt missing a required placeholder: the settings page names the fields.
    if (error.status === 422 && error.code === 'missing_placeholders') {
      throw new FeaturePromptsError(error.detail as FeaturePromptsValidationError);
    }
    throw error;
  }

  // Success path: require a valid JSON body. Swallowing parse errors here
  // would let an invalid success response be returned as FeaturePrompts
  // with undefined fields — caller code would then read .cover_letter_prompt
  // and get surprising behavior. Let the parse error propagate.
  return (await res.json()) as FeaturePrompts;
}

// API Key Management types
export type ApiKeyProvider =
  | 'openai'
  | 'azure_foundry'
  | 'anthropic'
  | 'google'
  | 'openrouter'
  | 'deepseek'
  | 'groq'
  | 'openai_compatible'
  | 'ollama';

// Map an LLM provider (the active-provider axis) to its key-store provider
// name. Mirrors the backend `_PROVIDER_KEY_MAP` (gemini → google; the local
// providers pass through). Keys are persisted under the key-store name.
export function llmProviderToKeyProvider(provider: LLMProvider): ApiKeyProvider {
  return guestKeyProvider(provider) as ApiKeyProvider;
}

export interface ApiKeyProviderStatus {
  provider: ApiKeyProvider;
  configured: boolean;
  masked_key: string | null;
}

export interface ApiKeyStatusResponse {
  providers: ApiKeyProviderStatus[];
}

export interface ApiKeysUpdateRequest {
  openai?: string;
  azure_foundry?: string;
  anthropic?: string;
  google?: string;
  openrouter?: string;
  deepseek?: string;
  groq?: string;
  openai_compatible?: string;
  ollama?: string;
}

export interface ApiKeysUpdateResponse {
  message: string;
  updated_providers: string[];
}

// Provider display names for API keys
export const API_KEY_PROVIDER_INFO: Record<ApiKeyProvider, { name: string; description: string }> =
  {
    openai: { name: 'OpenAI', description: 'GPT-4, GPT-4o, etc.' },
    azure_foundry: { name: 'Azure AI Foundry', description: 'Azure AI Inference models' },
    anthropic: { name: 'Anthropic', description: 'Claude 3.5, Claude 4, etc.' },
    google: { name: 'Google', description: 'Gemini 1.5, Gemini 2, etc.' },
    openrouter: { name: 'OpenRouter', description: 'Access multiple providers' },
    deepseek: { name: 'DeepSeek', description: 'DeepSeek chat models' },
    groq: { name: 'Groq', description: 'Llama, Mixtral, Gemma on Groq' },
    openai_compatible: { name: 'OpenAI-Compatible', description: 'Self-hosted / proxy endpoints' },
    ollama: { name: 'Ollama', description: 'Local Ollama server' },
  };

// Fetch API key status for all providers (from browser storage; masked)
export async function fetchApiKeyStatus(): Promise<ApiKeyStatusResponse> {
  const keys = getGuestApiKeys();
  return {
    providers: (Object.keys(API_KEY_PROVIDER_INFO) as ApiKeyProvider[]).map((provider) => {
      const key = keys[provider];
      return {
        provider,
        configured: Boolean(key),
        masked_key: key ? `••••${key.slice(-4)}` : null,
      };
    }),
  };
}

// Update API keys for one or more providers (browser storage only; an
// empty value clears that provider's key)
export async function updateApiKeys(keys: ApiKeysUpdateRequest): Promise<ApiKeysUpdateResponse> {
  const updated: string[] = [];
  for (const [provider, key] of Object.entries(keys)) {
    if (key === undefined) continue;
    setGuestApiKey(provider, key);
    if (key.trim()) updated.push(provider);
  }
  return { message: 'API keys saved in this browser.', updated_providers: updated };
}

// Delete API key for a specific provider (browser storage only)
export async function deleteApiKey(provider: ApiKeyProvider): Promise<void> {
  deleteGuestApiKey(provider);
}

// Clear all API keys (browser storage only)
export async function clearAllApiKeys(): Promise<void> {
  clearGuestApiKeys();
}

// Reset database
export async function resetDatabase(): Promise<void> {
  const res = await apiFetch('/config/reset', {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm: 'RESET_ALL_DATA' }),
  });

  if (!res.ok) throw await apiError(res, `Failed to reset database (status ${res.status}).`);

  // A reset means everything goes, including the guest data in this browser.
  clearGuestData();
}
