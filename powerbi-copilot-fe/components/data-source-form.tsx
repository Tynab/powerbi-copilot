"use client";

import { Database, KeyRound, LoaderCircle, Lock, PlugZap, Server } from "lucide-react";
import { useState } from "react";

import type { DataSourceConnectInput, DataSourceConnectResponse, DatabaseKind, SslMode } from "@/lib/types";

const defaults: Record<DatabaseKind, Pick<DataSourceConnectInput, "kind" | "port">> = {
  postgresql: { kind: "postgresql", port: 5432 },
  mysql: { kind: "mysql", port: 3306 },
};

const sslOptions: { value: SslMode; label: string }[] = [
  { value: "verify-full", label: "Verify certificate (recommended for remote servers)" },
  { value: "require", label: "Encrypt, do not verify certificate" },
  { value: "prefer", label: "Use TLS if the server offers it (local / demo)" },
];

export function DataSourceForm({
  connecting,
  onConnect,
}: {
  connecting: boolean;
  onConnect: (input: DataSourceConnectInput) => Promise<DataSourceConnectResponse>;
}) {
  const [kind, setKind] = useState<DatabaseKind>("postgresql");
  const [form, setForm] = useState<DataSourceConnectInput>({
    ...defaults.postgresql,
    ssl_mode: "require",
    host: "",
    database: "",
    username: "",
    password: "",
    schema_name: "",
  });
  const [error, setError] = useState<string | null>(null);

  const updateKind = (nextKind: DatabaseKind) => {
    setKind(nextKind);
    setForm((current) => ({ ...current, ...defaults[nextKind] }));
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    try {
      await onConnect({
        ...form,
        kind,
        host: form.host.trim(),
        database: form.database.trim(),
        username: form.username.trim(),
        // In MySQL the database is the schema, so the field is not sent.
        schema_name: kind === "postgresql" ? form.schema_name?.trim() || null : null,
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Connection failed");
    }
  };

  return (
    <form className="rounded-lg border border-[#e3e9f5] bg-white p-4 shadow-xl" onSubmit={submit}>
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-[#17213b]">Connect data source</h2>
          <p className="mt-1 text-xs text-[#71809c]">Credentials are kept in backend memory only, never in the browser.</p>
        </div>
        <div className="grid size-10 place-items-center rounded-lg bg-[#536be8]/10 text-[#f2c94c]">
          <PlugZap size={18} />
        </div>
      </div>

      <div className="mt-5 grid grid-cols-2 gap-2 rounded-lg border border-[#e3e9f5] bg-[#f8faff] p-1">
        {(["postgresql", "mysql"] as const).map((option) => (
          <button
            className={`rounded-md px-3 py-2 text-xs font-semibold transition ${kind === option ? "bg-[#536be8] text-white" : "text-[#71809c] hover:bg-[#eef1ff] hover:text-[#17213b]"}`}
            aria-pressed={kind === option}
            key={option}
            onClick={() => updateKind(option)}
            type="button"
          >
            {option === "postgresql" ? "PostgreSQL" : "MySQL"}
          </button>
        ))}
      </div>

      <div className="mt-4 grid gap-3 md:grid-cols-2">
        <Field icon={<Server size={14} />} label="Host">
          <input required value={form.host} onChange={(event) => setForm({ ...form, host: event.target.value })} placeholder="db.example.com" />
        </Field>
        <Field icon={<Database size={14} />} label="Port">
          <input required type="number" min={1} max={65535} value={form.port} onChange={(event) => setForm({ ...form, port: Number(event.target.value) })} />
        </Field>
        <Field icon={<Database size={14} />} label="Database">
          <input required value={form.database} onChange={(event) => setForm({ ...form, database: event.target.value })} placeholder="analytics" />
        </Field>
        {kind === "postgresql" && (
        <Field icon={<Database size={14} />} label="Schema">
          <input value={form.schema_name ?? ""} onChange={(event) => setForm({ ...form, schema_name: event.target.value })} placeholder={kind === "postgresql" ? "public" : "optional"} />
        </Field>
        )}
        <Field icon={<KeyRound size={14} />} label="Username">
          <input required value={form.username} onChange={(event) => setForm({ ...form, username: event.target.value })} placeholder="readonly_user" />
        </Field>
        <Field icon={<Lock size={14} />} label="Password">
          <input required type="password" autoComplete="current-password" value={form.password} onChange={(event) => setForm({ ...form, password: event.target.value })} placeholder="••••••••" />
        </Field>
      </div>

      <label className="mt-4 block text-xs text-[#71809c]">
        <span className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-[#71809c]">
          <Lock size={14} />
          SSL/TLS
        </span>
        <select
          className="h-10 w-full rounded-md border border-[#e3e9f5] bg-white px-3 text-sm text-[#17213b] outline-none focus:border-[#536be8]"
          onChange={(event) => setForm({ ...form, ssl_mode: event.target.value as SslMode })}
          value={form.ssl_mode}
        >
          {sslOptions.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </label>

      {error && <div role="alert" className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{error}</div>}

      <button className="mt-5 flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-[#536be8] text-sm font-semibold text-white hover:bg-[#4358d6]" disabled={connecting} type="submit">
        {connecting ? <LoaderCircle className="animate-spin" size={16} /> : <PlugZap size={16} />}
        Connect and read schema
      </button>
    </form>
  );
}

function Field({ icon, label, children }: { icon: React.ReactNode; label: string; children: React.ReactElement<React.InputHTMLAttributes<HTMLInputElement>> }) {
  return (
    <label className="block">
      <span className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-[#71809c]">
        {icon}
        {label}
      </span>
      {children && (
        <div className="[&_input]:h-10 [&_input]:w-full [&_input]:rounded-md [&_input]:border [&_input]:border-[#e3e9f5] [&_input]:bg-white [&_input]:px-3 [&_input]:text-sm [&_input]:text-[#17213b] [&_input]:outline-none [&_input]:transition [&_input]:placeholder:text-[#9aa4b2] focus-within:[&_input]:border-[#536be8]">
          {children}
        </div>
      )}
    </label>
  );
}
