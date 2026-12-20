import type {
  DashboardResponse,
  DataSourceConnectInput,
  DataSourceConnectResponse,
  DataSourceSummary,
  MetaResponse,
} from "@/lib/types";

export const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/+$/, "");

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

async function request<T>(path: string, options?: RequestInit, fetcher: typeof fetch = fetch): Promise<T> {
  let response: Response;
  try {
    response = await fetcher(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        ...(options?.body ? { "Content-Type": "application/json" } : {}),
        ...(options?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiError(`Cannot reach the backend at ${API_BASE_URL}. Is it running?`, 0);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(errorMessage(body, response.status), response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function createApi(fetcher: typeof fetch = fetch) {
  return {
    meta: () => request<MetaResponse>("/api/meta", undefined, fetcher),
    connect: (payload: DataSourceConnectInput) =>
      request<DataSourceConnectResponse>(
        "/api/datasources/connect",
        { method: "POST", body: JSON.stringify(payload) },
        fetcher,
      ),
    datasource: (connectionId: string) =>
      request<DataSourceSummary>(`/api/datasources/${encodeURIComponent(connectionId)}`, undefined, fetcher),
    disconnect: (connectionId: string) =>
      request<void>(`/api/datasources/${encodeURIComponent(connectionId)}`, { method: "DELETE" }, fetcher),
    dashboard: (connectionId: string, objective?: string) =>
      request<DashboardResponse>(
        "/api/dashboard/generate",
        { method: "POST", body: JSON.stringify({ connection_id: connectionId, objective: objective || null }) },
        fetcher,
      ),
    copilot: (connectionId: string, prompt: string) =>
      request<DashboardResponse>(
        "/api/copilot/query",
        { method: "POST", body: JSON.stringify({ connection_id: connectionId, prompt }) },
        fetcher,
      ),
  };
}

export const api = createApi((...args) => fetch(...args));
