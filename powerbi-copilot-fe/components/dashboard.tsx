"use client";

import { Activity, CircleAlert, LoaderCircle, LogOut, RefreshCcw, ShieldCheck, Sparkles, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { clearConnection, loadConnection } from "@/lib/connection-store";
import type { DashboardResponse, DataSourceConnectResponse, MetaResponse, Widget } from "@/lib/types";
import { ChartWidget } from "./chart-widget";
import { CopilotBox } from "./copilot-box";
import { SchemaPanel } from "./schema-panel";

const DEFAULT_TITLE = "Data Augmented BI Copilot";
const DEFAULT_MESSAGE =
  "Connect a database to turn natural-language questions into safe SQL and visual dashboards.";

export function Dashboard() {
  const [meta, setMeta] = useState<MetaResponse | null>(null);
  const [connection, setConnection] = useState<DataSourceConnectResponse | null>(null);
  const [checkingConnection, setCheckingConnection] = useState(true);
  const [title, setTitle] = useState(DEFAULT_TITLE);
  const [message, setMessage] = useState(DEFAULT_MESSAGE);
  const [widgets, setWidgets] = useState<Widget[]>([]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .meta()
      .then((value) => {
        if (!cancelled) setMeta(value);
      })
      .catch(() => null);

    const saved = loadConnection();
    // Confirm the backend still knows this connection (it is lost on restart).
    const check = saved ? api.datasource(saved.connection_id) : Promise.reject(null);
    check
      .then(() => {
        if (!cancelled) setConnection(saved);
      })
      .catch((reason: unknown) => {
        if (cancelled || !saved) return;
        if (reason instanceof ApiError && reason.isNotFound) {
          clearConnection();
          setError("The saved connection has expired. Please connect the data source again.");
        } else {
          // Backend unreachable: keep the saved connection and show the reason.
          setConnection(saved);
          setError(reason instanceof Error ? reason.message : "Cannot reach the backend.");
        }
      })
      .finally(() => {
        if (!cancelled) setCheckingConnection(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const resetDashboard = useCallback(() => {
    setTitle(DEFAULT_TITLE);
    setMessage(DEFAULT_MESSAGE);
    setWidgets([]);
    setWarnings([]);
  }, []);

  const forgetConnection = useCallback(() => {
    clearConnection();
    setConnection(null);
    resetDashboard();
  }, [resetDashboard]);

  const run = async (action: (connectionId: string) => Promise<DashboardResponse>, fallback: string) => {
    if (!connection) {
      setError("Connect a data source first.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const dashboard = await action(connection.connection_id);
      setTitle(dashboard.title);
      setMessage(dashboard.message);
      setWidgets(dashboard.widgets);
      setWarnings(dashboard.warnings ?? []);
    } catch (reason) {
      if (reason instanceof ApiError && reason.isNotFound) {
        forgetConnection();
        setError("The connection has expired on the backend. Please connect the data source again.");
      } else {
        setError(reason instanceof Error ? reason.message : fallback);
      }
    } finally {
      setLoading(false);
    }
  };

  const ask = (value: string) => run((id) => api.copilot(id, value), "Copilot query failed");
  const regenerateOverview = () => run((id) => api.dashboard(id), "Dashboard generation failed");

  const disconnect = async () => {
    if (!connection) return;
    try {
      await api.disconnect(connection.connection_id);
    } catch {
      // Already gone on the backend; forgetting it locally is enough.
    }
    forgetConnection();
    setError(null);
  };

  const connected = connection !== null;

  return (
    <main className="min-h-screen px-4 py-5 md:px-7">
      <div className="mx-auto max-w-[1500px]">
        <nav className="mb-5 flex items-center justify-between rounded-xl border border-[#e3e9f5] bg-white px-4 py-2 shadow-sm">
          <b className="text-sm text-[#536be8]">{meta?.app_name ?? DEFAULT_TITLE}</b>
          <div className="flex items-center gap-1 text-xs">
            <Link href="/" className="rounded-lg bg-[#eef1ff] px-3 py-2 font-semibold text-[#536be8]">
              Dashboard
            </Link>
            <Link href="/data-sources" className="rounded-lg px-3 py-2 text-[#71809c] hover:bg-[#f4f6ff]">
              Data Sources
            </Link>
            <a href="#copilot" className="rounded-lg px-3 py-2 text-[#71809c] hover:bg-[#f4f6ff]">
              Copilot
            </a>
          </div>
        </nav>

        <header className="flex flex-col justify-between gap-4 border-b border-[#2d3544] pb-5 lg:flex-row lg:items-center">
          <div>
            <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase text-[#536be8]">
              <Sparkles size={14} />
              Data Augmented Generation
            </div>
            <h1 className="text-3xl font-semibold text-white md:text-4xl">{title}</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-[#9aa4b2]">{message}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <StatusPill icon={<ShieldCheck size={14} />} label="Read-only SQL guard" />
            <StatusPill
              icon={<Activity size={14} />}
              label={meta ? (meta.copilot_mode === "openai" ? meta.model : "Heuristic mode") : "Backend offline?"}
            />
            <button
              className="flex h-9 items-center gap-2 rounded-lg border border-[#334052] px-3 text-xs text-[#cbd3de] hover:border-[#63d5ca] hover:text-white"
              disabled={!connected || loading}
              onClick={regenerateOverview}
              type="button"
            >
              <RefreshCcw size={14} />
              Overview
            </button>
            {connected && (
              <button
                className="flex h-9 items-center gap-2 rounded-lg border border-[#334052] px-3 text-xs text-[#cbd3de] hover:border-red-300 hover:text-red-600"
                disabled={loading}
                onClick={disconnect}
                type="button"
              >
                <LogOut size={14} />
                Disconnect
              </button>
            )}
          </div>
        </header>

        <div className="mt-5 grid gap-5 xl:grid-cols-[300px_minmax(0,1fr)]">
          <SchemaPanel
            schema={connection?.schema ?? null}
            suggestions={connection?.suggested_questions ?? []}
            onSuggestion={setPrompt}
          />

          <section className="min-w-0" id="copilot">
            <CopilotBox
              disabled={!connected || loading}
              loading={loading}
              prompt={prompt}
              onPromptChange={setPrompt}
              onSubmit={ask}
            />
            {error && (
              <div
                className="mt-4 flex items-start gap-2 rounded-lg border border-[#6a3235] bg-[#351f25] px-3 py-3 text-sm text-[#ffb1b1]"
                role="alert"
              >
                <CircleAlert className="mt-0.5 shrink-0" size={16} />
                <span>{error}</span>
              </div>
            )}
            {warnings.length > 0 && (
              <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-3 text-xs text-amber-800">
                <div className="mb-1 flex items-center gap-2 font-semibold">
                  <TriangleAlert size={14} />
                  {warnings.length} widget(s) were skipped
                </div>
                <ul className="list-disc space-y-0.5 pl-5">
                  {warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </div>
            )}
            {loading && (
              <div
                className="mt-4 flex items-center gap-2 rounded-lg border border-[#334052] bg-[#111721] px-3 py-3 text-sm text-[#cbd3de]"
                role="status"
              >
                <LoaderCircle className="animate-spin text-[#536be8]" size={16} />
                Copilot is reading the schema, generating safe SQL and building visuals.
              </div>
            )}

            {widgets.length === 0 ? (
              <EmptyState
                checking={checkingConnection}
                connected={connected}
                loading={loading}
                onOverview={regenerateOverview}
              />
            ) : (
              <div className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-12">
                {widgets.map((widget) => (
                  <ChartWidget key={widget.id} widget={widget} />
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </main>
  );
}

function StatusPill({ icon, label }: { icon: React.ReactNode; label: string }) {
  return (
    <div className="flex h-9 items-center gap-2 rounded-lg border border-[#334052] bg-[#121720] px-3 text-xs text-[#cbd3de]">
      <span className="text-[#63d5ca]">{icon}</span>
      {label}
    </div>
  );
}

function EmptyState({
  checking,
  connected,
  loading,
  onOverview,
}: {
  checking: boolean;
  connected: boolean;
  loading: boolean;
  onOverview: () => void;
}) {
  return (
    <div className="mt-5 grid min-h-[480px] place-items-center rounded-lg border border-dashed border-[#334052] bg-[#111721] px-6 text-center">
      <div>
        <div className="mx-auto grid size-12 place-items-center rounded-lg bg-[#63d5ca]/12 text-[#63d5ca]">
          <Sparkles size={22} />
        </div>
        {checking ? (
          <p className="mt-4 text-sm text-[#9aa4b2]">Checking the saved connection…</p>
        ) : connected ? (
          <>
            <h2 className="mt-4 text-lg font-semibold text-white">Connected and ready</h2>
            <p className="mt-2 max-w-md text-sm leading-6 text-[#9aa4b2]">
              Generate an overview dashboard, pick a suggested prompt or ask your own question.
            </p>
            <button
              className="mt-5 inline-flex rounded-lg bg-[#536be8] px-4 py-2 text-sm font-semibold text-white"
              disabled={loading}
              onClick={onOverview}
              type="button"
            >
              Generate overview
            </button>
          </>
        ) : (
          <>
            <h2 className="mt-4 text-lg font-semibold text-white">Waiting for your data</h2>
            <p className="mt-2 max-w-md text-sm leading-6 text-[#9aa4b2]">
              Connect PostgreSQL or MySQL, then ask for a dashboard, trend analysis, KPI overview or table
              exploration.
            </p>
            <Link
              href="/data-sources"
              className="mt-5 inline-flex rounded-lg bg-[#536be8] px-4 py-2 text-sm font-semibold text-white"
            >
              Connect data source
            </Link>
          </>
        )}
      </div>
    </div>
  );
}
