import { describe, expect, it } from "vitest";

import { CONNECTION_STORAGE_KEY, clearConnection, loadConnection, saveConnection } from "@/lib/connection-store";
import type { DataSourceConnectResponse } from "@/lib/types";

function memoryStorage() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
    removeItem: (key: string) => void values.delete(key),
    values,
  };
}

const connection: DataSourceConnectResponse = {
  connection_id: "abc",
  status: "connected",
  schema: { dialect: "postgresql", database: "sales", tables: [] },
  suggested_questions: ["Overview"],
};

describe("connection store", () => {
  it("round-trips a saved connection", () => {
    const storage = memoryStorage();
    saveConnection(connection, storage);
    expect(loadConnection(storage)).toEqual(connection);
    clearConnection(storage);
    expect(loadConnection(storage)).toBeNull();
  });

  it("removes corrupt or outdated entries instead of crashing", () => {
    const storage = memoryStorage();
    storage.setItem(CONNECTION_STORAGE_KEY, "{not json");
    expect(loadConnection(storage)).toBeNull();
    expect(storage.values.has(CONNECTION_STORAGE_KEY)).toBe(false);

    storage.setItem(CONNECTION_STORAGE_KEY, JSON.stringify({ connection_id: 1 }));
    expect(loadConnection(storage)).toBeNull();
    expect(storage.values.has(CONNECTION_STORAGE_KEY)).toBe(false);
  });

  it("works without storage (server rendering)", () => {
    expect(loadConnection(null)).toBeNull();
    expect(() => saveConnection(connection, null)).not.toThrow();
  });
});
