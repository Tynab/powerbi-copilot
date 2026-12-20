"use client";

import { Activity, CircleAlert, LoaderCircle, RefreshCcw, ShieldCheck, Sparkles } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { DashboardResponse, MetaResponse, Widget } from "@/lib/types";
import { ChartWidget } from "./chart-widget";
import { CopilotBox } from "./copilot-box";

export function Dashboard() {
  const [meta, setMeta] = useState<MetaResponse | null>(null);
  const [connectionId, setConnectionId] = useState<string | null>(null);
  const [title, setTitle] = useState("Data Augmented BI Copilot");
  const [message, setMessage] = useState("Connect a database to turn natural-language questions into safe SQL and visual dashboards.");
  const [widgets, setWidgets] = useState<Widget[]>([]);
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.meta().then(setMeta).catch(() => null);
    const saved = localStorage.getItem("dag-connection");
    if (saved) {
      const connection = JSON.parse(saved);
      setConnectionId(connection.connection_id);
    }
  }, []);

  const applyDashboard = (dashboard: DashboardResponse) => {
    setTitle(dashboard.title);
    setMessage(dashboard.message);
    setWidgets(dashboard.widgets);
  };

  const ask = async (value: string) => {
    if (!connectionId) {
      setError("Connect a data source first.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      applyDashboard(await api.copilot(connectionId, value));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Copilot query failed");
    } finally {
      setLoading(false);
    }
  };

  const regenerateOverview = async () => {
    if (!connectionId) return;
    setLoading(true);
    setError(null);
    try {
      applyDashboard(await api.dashboard(connectionId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Dashboard generation failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="min-h-screen px-4 py-5 md:px-7">
      <div className="mx-auto max-w-[1500px]">
        <nav className="mb-5 flex items-center justify-between rounded-xl border border-[#e3e9f5] bg-white px-4 py-2 shadow-sm"><b className="text-sm text-[#536be8]">DataFlow AI</b><div className="flex items-center gap-1 text-xs"><Link href="/" className="rounded-lg bg-[#eef1ff] px-3 py-2 font-semibold text-[#536be8]">Dashboard</Link><Link href="/data-sources" className="rounded-lg px-3 py-2 text-[#71809c] hover:bg-[#f4f6ff]">Data Sources</Link><a href="#copilot" className="rounded-lg px-3 py-2 text-[#71809c] hover:bg-[#f4f6ff]">Copilot</a></div></nav>
        <header className="flex flex-col justify-between gap-4 border-b border-[#2d3544] pb-5 lg:flex-row lg:items-center">
          <div>
            <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase text-[#f2c94c]">
              <Sparkles size={14} />
              Data Augmented Generation
            </div>
            <h1 className="text-3xl font-semibold text-white md:text-4xl">{title}</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-[#9aa4b2]">{message}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <StatusPill icon={<ShieldCheck size={14} />} label="Read-only SQL guard" />
            <StatusPill icon={<Activity size={14} />} label={meta?.copilot_mode === "openai" ? meta.model : "Heuristic mode"} />
            <button className="flex h-9 items-center gap-2 rounded-lg border border-[#334052] px-3 text-xs text-[#cbd3de] hover:border-[#63d5ca] hover:text-white" disabled={!connectionId || loading} onClick={regenerateOverview} type="button">
              <RefreshCcw size={14} />
              Overview
            </button>
          </div>
        </header>

        <div className="mt-5">
          <section className="min-w-0" id="copilot">
            <CopilotBox disabled={!connectionId || loading} loading={loading} prompt={prompt} onPromptChange={setPrompt} onSubmit={ask} />
            {error && (
              <div className="mt-4 flex items-start gap-2 rounded-lg border border-[#6a3235] bg-[#351f25] px-3 py-3 text-sm text-[#ffb1b1]">
                <CircleAlert className="mt-0.5 shrink-0" size={16} />
                <span>{error}</span>
              </div>
            )}
            {loading && (
              <div className="mt-4 flex items-center gap-2 rounded-lg border border-[#334052] bg-[#111721] px-3 py-3 text-sm text-[#cbd3de]">
                <LoaderCircle className="animate-spin text-[#f2c94c]" size={16} />
                Copilot is reading schema, generating safe SQL and building visuals.
              </div>
            )}

            {widgets.length === 0 ? (
              <EmptyState />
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

function EmptyState() {
  return (
    <div className="mt-5 grid min-h-[520px] place-items-center rounded-lg border border-dashed border-[#334052] bg-[#111721] px-6 text-center">
      <div>
        <div className="mx-auto grid size-12 place-items-center rounded-lg bg-[#63d5ca]/12 text-[#63d5ca]">
          <Sparkles size={22} />
        </div>
        <h2 className="mt-4 text-lg font-semibold text-white">Waiting for your data</h2>
        <p className="mt-2 max-w-md text-sm leading-6 text-[#9aa4b2]">Connect PostgreSQL or MySQL, then ask for a dashboard, trend analysis, KPI overview or table exploration.</p>
        <Link href="/data-sources" className="mt-5 inline-flex rounded-lg bg-[#536be8] px-4 py-2 text-sm font-semibold text-white">Connect data source</Link>
      </div>
    </div>
  );
}
