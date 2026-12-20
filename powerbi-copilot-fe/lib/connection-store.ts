import type { DataSourceConnectResponse } from "@/lib/types";

export const CONNECTION_STORAGE_KEY = "dag-connection";

type KeyValueStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function browserStorage(): KeyValueStorage | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function isConnection(value: unknown): value is DataSourceConnectResponse {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<DataSourceConnectResponse>;
  return (
    typeof candidate.connection_id === "string" &&
    !!candidate.schema &&
    Array.isArray(candidate.schema.tables) &&
    Array.isArray(candidate.suggested_questions)
  );
}

/** Read the saved connection; corrupt or outdated entries are removed. */
export function loadConnection(storage: KeyValueStorage | null = browserStorage()): DataSourceConnectResponse | null {
  if (!storage) return null;
  const raw = storage.getItem(CONNECTION_STORAGE_KEY);
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (isConnection(parsed)) return parsed;
  } catch {
    // fall through and clean up
  }
  storage.removeItem(CONNECTION_STORAGE_KEY);
  return null;
}

export function saveConnection(
  connection: DataSourceConnectResponse,
  storage: KeyValueStorage | null = browserStorage(),
): void {
  storage?.setItem(CONNECTION_STORAGE_KEY, JSON.stringify(connection));
}

export function clearConnection(storage: KeyValueStorage | null = browserStorage()): void {
  storage?.removeItem(CONNECTION_STORAGE_KEY);
}
