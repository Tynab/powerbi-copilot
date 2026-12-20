import type {
  DashboardResponse,
  DataSourceConnectInput,
  DataSourceConnectResponse,
  DataSourceSummary,
  MetaResponse,
} from "@/lib/types";

export const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/+$/, "");
export const API_KEY_STORAGE_KEY = "copilot-api-key";
/** LLM requests can take a while, but the UI should never wait forever. */
export const REQUEST_TIMEOUT_MS = 180_000;

/** The backend API key (only needed when the backend sets APP_API_KEY). */
export function readApiKey(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(API_KEY_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function storeApiKey(value: string | null): void {
  if (typeof window === "undefined") return;
  try {
    if (value) window.localStorage.setItem(API_KEY_STORAGE_KEY, value);
    else window.localStorage.removeItem(API_KEY_STORAGE_KEY);
  } catch {
    // storage unavailable (private mode); the key just is not remembered
  }
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }

  get isNotFound() {
    return this.status === 404;
  }

  get isUnauthorized() {
    return this.status === 401;
  }
}

function errorMessage(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{ loc, msg }, ...]
    return detail
      .map((item) => {
        const entry = item as { loc?: unknown[]; msg?: string };
        const field = Array.isArray(entry.loc) ? entry.loc.filter((part) => part !== "body").join(".") : "";
        return field ? `${field}: ${entry.msg ?? "invalid"}` : (entry.msg ?? "invalid");
      })
      .join("; ");
  }
  return `Request failed with status ${status}`;
}

type ClientOptions = {
  fetcher?: typeof fetch;
  getApiKey?: () => string | null;
  timeoutMs?: number;
};

async function request<T>(path: string, options: RequestInit | undefined, client: Required<ClientOptions>): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), client.timeoutMs);
  const apiKey = client.getApiKey();
  let response: Response;
  try {
    response = await client.fetcher(`${API_BASE_URL}${path}`, {
      ...options,
      signal: controller.signal,
      headers: {
        ...(options?.body ? { "Content-Type": "application/json" } : {}),
        ...(apiKey ? { "X-API-Key": apiKey } : {}),
        ...(options?.headers ?? {}),
      },
    });
  } catch {
    if (controller.signal.aborted) {
      throw new ApiError("The backend took too long to answer. Please try again.", 408);
    }
    throw new ApiError(`Cannot reach the backend at ${API_BASE_URL}. Is it running?`, 0);
  } finally {
    clearTimeout(timer);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(errorMessage(body, response.status), response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function createApi(options: ClientOptions | typeof fetch = {}) {
  const settings: ClientOptions = typeof options === "function" ? { fetcher: options } : options;
  const client: Required<ClientOptions> = {
    fetcher: settings.fetcher ?? ((...args) => fetch(...args)),
    getApiKey: settings.getApiKey ?? readApiKey,
    timeoutMs: settings.timeoutMs ?? REQUEST_TIMEOUT_MS,
  };
  return {
    meta: () => request<MetaResponse>("/api/meta", undefined, client),
    connect: (payload: DataSourceConnectInput) =>
      request<DataSourceConnectResponse>(
        "/api/datasources/connect",
        { method: "POST", body: JSON.stringify(payload) },
        client,
      ),
    datasource: (connectionId: string) =>
      request<DataSourceSummary>(`/api/datasources/${encodeURIComponent(connectionId)}`, undefined, client),
    disconnect: (connectionId: string) =>
      request<void>(`/api/datasources/${encodeURIComponent(connectionId)}`, { method: "DELETE" }, client),
    dashboard: (connectionId: string, objective?: string) =>
      request<DashboardResponse>(
        "/api/dashboard/generate",
        { method: "POST", body: JSON.stringify({ connection_id: connectionId, objective: objective || null }) },
        client,
      ),
    copilot: (connectionId: string, prompt: string) =>
      request<DashboardResponse>(
        "/api/copilot/query",
        { method: "POST", body: JSON.stringify({ connection_id: connectionId, prompt }) },
        client,
      ),
  };
}

export const api = createApi();
