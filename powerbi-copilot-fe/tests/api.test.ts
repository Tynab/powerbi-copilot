import { describe, expect, it, vi } from "vitest";

import { ApiError, createApi } from "@/lib/api";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("api client", () => {
  it("sends JSON and returns the parsed body", async () => {
    const fetcher = vi.fn(async () => jsonResponse(200, { title: "T", widgets: [] }));
    const api = createApi(fetcher as unknown as typeof fetch);
    const result = await api.copilot("id-1", "revenue by month");
    expect(result).toEqual({ title: "T", widgets: [] });
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/api\/copilot\/query$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ connection_id: "id-1", prompt: "revenue by month" });
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it("raises ApiError with the backend detail and status", async () => {
    const api = createApi((async () => jsonResponse(404, { detail: "Unknown connection" })) as unknown as typeof fetch);
    const error = await api.dashboard("missing").catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(404);
    expect((error as ApiError).isNotFound).toBe(true);
    expect((error as ApiError).message).toBe("Unknown connection");
  });

  it("turns FastAPI validation errors into readable text", async () => {
    const api = createApi(
      (async () =>
        jsonResponse(422, {
          detail: [{ loc: ["body", "port"], msg: "Input should be less than 65536" }],
        })) as unknown as typeof fetch,
    );
    await expect(
      api.connect({
        kind: "postgresql",
        host: "h",
        port: 70000,
        database: "d",
        username: "u",
        password: "p",
        ssl_mode: "require",
      }),
    ).rejects.toThrow("port: Input should be less than 65536");
  });

  it("explains when the backend is unreachable", async () => {
    const api = createApi((async () => {
      throw new TypeError("fetch failed");
    }) as unknown as typeof fetch);
    await expect(api.meta()).rejects.toThrow(/Cannot reach the backend/);
  });

  it("handles 204 on disconnect and encodes ids", async () => {
    const fetcher = vi.fn(async () => new Response(null, { status: 204 }));
    const api = createApi(fetcher as unknown as typeof fetch);
    await expect(api.disconnect("a/b")).resolves.toBeUndefined();
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/api\/datasources\/a%2Fb$/);
    expect(init.method).toBe("DELETE");
  });

  it("sends the API key when one is stored", async () => {
    const fetcher = vi.fn(async () => jsonResponse(200, {}));
    const api = createApi({ fetcher: fetcher as unknown as typeof fetch, getApiKey: () => "k-123" });
    await api.meta();
    const [, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.headers as Record<string, string>)["X-API-Key"]).toBe("k-123");
  });

  it("reports 401 as unauthorized", async () => {
    const api = createApi({
      fetcher: (async () => jsonResponse(401, { detail: "Missing or wrong API key" })) as unknown as typeof fetch,
      getApiKey: () => null,
    });
    const error = (await api.meta().catch((reason: unknown) => reason)) as ApiError;
    expect(error.isUnauthorized).toBe(true);
  });

  it("gives up on a request that hangs", async () => {
    const fetcher = vi.fn(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    );
    const api = createApi({ fetcher: fetcher as unknown as typeof fetch, getApiKey: () => null, timeoutMs: 20 });
    await expect(api.meta()).rejects.toMatchObject({ status: 408 });
  });
});
