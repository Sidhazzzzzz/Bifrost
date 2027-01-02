export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/$/, "");

export type BifrostProfile = "eco" | "balanced" | "quality" | "aggressive";
export type CacheStatus = "L1_EXACT" | "L2_SEMANTIC" | "MISS" | "BYPASS" | string;

export interface OverviewMetrics {
  tenant_id: string;
  days: number;
  total_requests: number;
  cache_hits_l1: number;
  cache_hits_l2: number;
  cache_hit_rate: number;
  tokens_orig: number;
  tokens_sent: number;
  tokens_saved: number;
  token_reduction_pct: number;
  cost_baseline_usd: number;
  cost_actual_usd: number;
  cost_saved_usd: number;
  cost_reduction_pct: number;
  avg_overhead_ms: number;
  p95_overhead_ms: number;
  avg_ttft_ms: number;
  total_redactions: number;
  routing_breakdown: {
    fast: number;
    frontier: number;
    escalated: number;
    cached: number;
  };
}

export interface TimeseriesPoint {
  date: string;
  requests: number;
  cache_hits: number;
  tokens_saved: number;
  cost_saved_usd: number;
  cost_spent_usd: number;
}

export interface TimeseriesResponse {
  tenant_id: string;
  days: number;
  series: TimeseriesPoint[];
}

export interface DiffPayload {
  original_preview?: string;
  compressed_preview?: string;
  tokens_orig?: number;
  tokens_sent?: number;
  ratio?: number;
  redaction_tags?: string[];
  [key: string]: unknown;
}

export interface TraceRecord {
  trace_id: string;
  tenant_id: string;
  created_at: string | null;
  profile: string;
  cache_status: CacheStatus;
  similarity_score: number | null;
  model_requested: string;
  model_served: string;
  escalated: boolean;
  tokens_in_orig: number;
  tokens_in_sent: number;
  tokens_saved: number;
  tokens_out: number;
  cost_baseline_usd: number;
  cost_actual_usd: number;
  cost_saved_usd: number;
  overhead_ms: number;
  ttft_ms: number;
  total_ms: number;
  redaction_count: number;
  stage_timings: Record<string, number>;
  diff_payload: DiffPayload;
}

export interface RequestListResponse {
  tenant_id: string;
  total: number;
  limit: number;
  offset: number;
  items: TraceRecord[];
}

export interface RequestFilters {
  limit?: number;
  offset?: number;
  cache_status?: string;
  model_served?: string;
  profile?: string;
  escalated?: boolean;
  q?: string;
}

export interface ApiKeyItem {
  id: string;
  key_prefix: string;
  role?: "owner" | "member";
  rpm_limit: number;
  daily_budget_usd: number;
  revoked_at: string | null;
  created_at: string | null;
}

export interface CreateKeyPayload {
  rpm_limit: number;
  daily_budget_usd: number;
}

export interface CreateKeyResponse extends ApiKeyItem {
  api_key: string;
}

export interface CreateWorkspaceResponse {
  tenant_id: string;
  name: string;
  api_key: string;
  key_prefix: string;
}

let getAuthToken: () => string | null = () => null;

export function setAuthTokenProvider(provider: () => string | null): void {
  getAuthToken = provider;
}

function authHeader(): Record<string, string> {
  const token = getAuthToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export interface RouterMeta {
  feature_version?: string;
  embedding_model?: string;
  embedding_dim?: number;
  structural_features?: string[];
  total_feature_dim?: number;
  metrics?: Record<string, number>;
  profile_thresholds?: Record<string, number>;
  escalation_margin?: number;
  onnx_size_bytes?: number;
  dataset?: { total: number; fast: number; frontier: number; [key: string]: unknown };
  [key: string]: unknown;
}

export interface CircuitBreakerSnapshot {
  state: "closed" | "open" | "half_open";
  consecutive_failures: number;
  seconds_until_retry: number;
}

export interface SystemStatus {
  sandbox_mode: boolean;
  embedder_mode: string;
  router_ready: boolean;
  router_meta: RouterMeta | null;
  cache_entries_in_memory: number;
  cache_stats: {
    entries_in_memory: number;
    tenants_in_memory?: number;
    max_global_entries?: number;
    max_entries_per_tenant?: number;
    ttl_seconds?: number;
  };
  circuit_breakers: Record<string, CircuitBreakerSnapshot>;
}

export interface BifrostHeaders {
  traceId: string | null;
  mode: string | null;
  cache: string | null;
  similarity: string | null;
  modelServed: string | null;
  tokensSaved: string | null;
  costSavedUsd: string | null;
  overheadMs: string | null;
  redactions: string | null;
  complexityScore: string | null;
  escalated: string | null;
}

export function extractBifrostHeaders(headers: Headers): BifrostHeaders {
  return {
    traceId: headers.get("X-Bifrost-Trace-Id"),
    mode: headers.get("X-Bifrost-Mode"),
    cache: headers.get("X-Bifrost-Cache"),
    similarity: headers.get("X-Bifrost-Similarity"),
    modelServed: headers.get("X-Bifrost-Model-Served"),
    tokensSaved: headers.get("X-Bifrost-Tokens-Saved"),
    costSavedUsd: headers.get("X-Bifrost-Cost-Saved-Usd"),
    overheadMs: headers.get("X-Bifrost-Overhead-Ms"),
    redactions: headers.get("X-Bifrost-Redactions"),
    complexityScore: headers.get("X-Bifrost-Complexity-Score"),
    escalated: headers.get("X-Bifrost-Escalated"),
  };
}

function extractErrorDetail(data: unknown, fallback: string): string {
  if (!data || typeof data !== "object") return fallback;
  const record = data as { detail?: unknown; error?: { message?: unknown } };
  if (typeof record.detail === "string" && record.detail.trim()) {
    return record.detail;
  }
  if (Array.isArray(record.detail)) {
    const msgs = record.detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) {
          const msg = (item as { msg?: unknown }).msg;
          return typeof msg === "string" ? msg : null;
        }
        return null;
      })
      .filter((m): m is string => Boolean(m && m.trim()));
    if (msgs.length > 0) return msgs.join("; ");
  }
  if (typeof record.error?.message === "string" && record.error.message.trim()) {
    return record.error.message;
  }
  return fallback;
}

export type GatewayState = "checking" | "online" | "waking" | "offline";

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function isNetworkOrColdStartError(err: unknown): boolean {
  if (err instanceof ApiError) {
    return err.status === 502 || err.status === 503 || err.status === 504;
  }
  if (!(err instanceof Error)) return false;
  if (err.name === "AbortError" || err.name === "TimeoutError") return true;
  if (err instanceof TypeError) return true;
  const msg = err.message.toLowerCase();
  return (
    msg.includes("failed to fetch") ||
    msg.includes("networkerror") ||
    msg.includes("load failed") ||
    msg.includes("timed out") ||
    msg.includes("timeout")
  );
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeader(),
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data: unknown = await res.json();
      detail = extractErrorDetail(data, detail);
    } catch {
      // Keep status text fallback when response body is not JSON.
    }
    throw new ApiError(detail, res.status);
  }
  return (await res.json()) as T;
}

export function getOverview(days = 7): Promise<OverviewMetrics> {
  return fetchJson(`/api/metrics/overview?days=${days}`);
}

export function getTimeseries(days = 14): Promise<TimeseriesResponse> {
  return fetchJson(`/api/metrics/timeseries?days=${days}`);
}

export function getRequests(
  filters: RequestFilters = {},
  signal?: AbortSignal
): Promise<RequestListResponse> {
  const params = new URLSearchParams();
  params.set("limit", String(filters.limit ?? 25));
  params.set("offset", String(filters.offset ?? 0));
  if (filters.cache_status) params.set("cache_status", filters.cache_status);
  if (filters.model_served) params.set("model_served", filters.model_served);
  if (filters.profile) params.set("profile", filters.profile);
  if (filters.escalated !== undefined) params.set("escalated", String(filters.escalated));
  if (filters.q?.trim()) params.set("q", filters.q.trim());
  return fetchJson(`/api/requests?${params.toString()}`, signal ? { signal } : undefined);
}

export function getRequestDetail(traceId: string, signal?: AbortSignal): Promise<TraceRecord> {
  return fetchJson(`/api/requests/${encodeURIComponent(traceId)}`, { signal });
}

export function getKeys(): Promise<ApiKeyItem[]> {
  return fetchJson("/api/keys");
}

export function createKey(payload: CreateKeyPayload): Promise<CreateKeyResponse> {
  return fetchJson("/api/keys", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function revokeKey(keyId: string): Promise<ApiKeyItem> {
  return fetchJson(`/api/keys/${encodeURIComponent(keyId)}`, {
    method: "DELETE",
  });
}

export function rotateKey(keyId: string): Promise<CreateKeyResponse> {
  return fetchJson(`/api/keys/${encodeURIComponent(keyId)}/rotate`, {
    method: "POST",
  });
}

export async function verifyWorkspaceKey(apiKey: string): Promise<{ tenant_id: string }> {
  const res = await fetch(`${API_BASE_URL}/api/metrics/overview?days=1`, {
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${apiKey.trim()}`,
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data: unknown = await res.json();
      detail = extractErrorDetail(data, detail);
    } catch {
      // Keep status text fallback when response body is not JSON.
    }
    throw new Error(detail);
  }
  return (await res.json()) as { tenant_id: string };
}

export function createWorkspace(name: string): Promise<CreateWorkspaceResponse> {
  return fetchJson("/api/workspaces", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export function getSystemStatus(signal?: AbortSignal): Promise<SystemStatus> {
  return fetchJson("/api/system/status", signal ? { signal } : undefined);
}

export type ChatRole = "system" | "user" | "assistant";

export interface ChatMessage {
  role: ChatRole;
  content: string;
}

export interface ChatCompletionParams {
  model: string;
  messages?: ChatMessage[];
  prompt?: string;
  profile: BifrostProfile;
  stream: boolean;
  cacheBypass: boolean;
  routePin: boolean;
  // In-memory BYOK only — never persist these to localStorage or sessionStorage.
  providerKey?: string;
  upstreamUrl?: string;
}

export interface ChatCompletionCallbacks {
  onHeaders: (headers: BifrostHeaders) => void;
  onChunk: (textDelta: string) => void;
  onDone: () => void;
  signal?: AbortSignal;
}

export async function runChatCompletion(
  params: ChatCompletionParams,
  callbacks: ChatCompletionCallbacks
): Promise<void> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Bifrost-Profile": params.profile,
    ...authHeader(),
  };
  if (params.cacheBypass) headers["X-Bifrost-Cache-Bypass"] = "true";
  if (params.routePin) headers["X-Bifrost-Route"] = "pinned";
  if (params.providerKey?.trim()) headers["X-Provider-Key"] = params.providerKey.trim();
  if (params.upstreamUrl?.trim()) headers["X-Upstream-URL"] = params.upstreamUrl.trim();

  const res = await fetch(`${API_BASE_URL}/v1/chat/completions`, {
    method: "POST",
    headers,
    signal: callbacks.signal,
    body: JSON.stringify({
      model: params.model,
      messages: params.messages ?? [{ role: "user", content: params.prompt ?? "" }],
      stream: params.stream,
    }),
  });

  const bifrostHeaders = extractBifrostHeaders(res.headers);
  if (res.ok || bifrostHeaders.traceId) {
    callbacks.onHeaders(bifrostHeaders);
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err: unknown = await res.json();
      detail = extractErrorDetail(err, detail);
    } catch {
      // Keep status code error.
    }
    throw new ApiError(detail, res.status);
  }

  const contentType = res.headers.get("content-type") || "";
  if (!params.stream || !contentType.includes("text/event-stream")) {
    const data = (await res.json()) as {
      choices?: Array<{ message?: { content?: string } }>;
    };
    const text = data.choices?.[0]?.message?.content ?? "";
    if (text) callbacks.onChunk(text);
    callbacks.onDone();
    return;
  }

  if (!res.body) {
    throw new Error("Streaming response body is unavailable");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let sawDone = false;

  const processLine = (rawLine: string): boolean => {
    const line = rawLine.trim();
    if (!line.startsWith("data:")) return false;
    const payload = line.slice(5).trim();
    if (!payload) return false;
    if (payload === "[DONE]") {
      sawDone = true;
      return true;
    }

    let parsed: {
      error?: { message?: string } | string;
      choices?: Array<{ delta?: { content?: string } }>;
    } | null = null;
    try {
      parsed = JSON.parse(payload) as {
        error?: { message?: string } | string;
        choices?: Array<{ delta?: { content?: string } }>;
      };
    } catch {
      // Ignore malformed keepalive/partial SSE frames.
      return false;
    }

    if (parsed?.error) {
      const errMsg =
        typeof parsed.error === "string"
          ? parsed.error
          : parsed.error.message || "Streaming request failed";
      throw new Error(errMsg);
    }

    const delta = parsed?.choices?.[0]?.delta?.content;
    if (delta) callbacks.onChunk(delta);
    return false;
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const rawLine of lines) {
        if (processLine(rawLine)) {
          callbacks.onDone();
          return;
        }
      }
    }

    buffer += decoder.decode();
    if (buffer.trim()) {
      processLine(buffer);
    }

    if (!sawDone) {
      throw new Error("Stream ended unexpectedly before completion");
    }
    callbacks.onDone();
  } finally {
    reader.releaseLock();
  }
}
