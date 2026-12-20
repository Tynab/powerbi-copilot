"use client";

import { Braces, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { chartOption } from "@/lib/chart-options";
import { echarts } from "@/lib/echarts";
import { formatCell, formatValue, humanize } from "@/lib/format";
import type { Widget } from "@/lib/types";

function EChart({ widget }: { widget: Widget }) {
  const ref = useRef<HTMLDivElement>(null);
  const option = useMemo(() => chartOption(widget), [widget]);

  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: "canvas" });
    chart.setOption(option);
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [option]);

  const summary = `${widget.title}: ${widget.chart_type} chart of ${widget.data.length} rows. Use "View SQL" or the table view for exact values.`;
  return <div ref={ref} className="h-full min-h-64 w-full" role="img" aria-label={summary} />;
}

function DataTable({ widget }: { widget: Widget }) {
  const columns = Object.keys(widget.data[0] ?? {});
  return (
    <div className="scrollbar-thin h-full max-h-[420px] overflow-auto rounded-md border border-[#e8edf7]">
      <table className="w-full border-collapse text-left text-xs">
        <thead className="sticky top-0 bg-[#f8faff] text-[10px] uppercase text-[#71809c]">
          <tr>
            {columns.map((column) => (
              <th className="px-3 py-2.5 font-semibold" key={column} scope="col">
                {humanize(column)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {widget.data.map((row, index) => (
            <tr className="border-t border-[#e8edf7] text-[#17213b]" key={index}>
              {columns.map((column) => (
                <td className="whitespace-nowrap px-3 py-2" key={column}>
                  {formatCell(row[column])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EmptyResult() {
  return (
    <div className="grid h-full min-h-24 place-items-center text-xs text-[#71809c]">
      The query returned no rows.
    </div>
  );
}

function SqlOverlay({ sql, onClose }: { sql: string; onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      aria-label="Generated SQL"
      aria-modal="true"
      className="absolute inset-0 z-10 flex flex-col rounded-lg border border-[#e3e9f5] bg-white/95 p-4 backdrop-blur"
      role="dialog"
    >
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-[#536be8]">Generated SQL</span>
        <button
          aria-label="Close SQL"
          className="rounded-md p-1 hover:bg-[#eef1ff]"
          onClick={onClose}
          ref={closeRef}
          type="button"
        >
          <X size={16} />
        </button>
      </div>
      <pre className="scrollbar-thin mt-3 min-h-0 flex-1 overflow-auto whitespace-pre-wrap rounded-md border border-[#e3e9f5] bg-[#f8faff] p-3 text-[11px] leading-5 text-[#17213b]">
        {sql}
      </pre>
    </div>
  );
}

export function ChartWidget({ widget }: { widget: Widget }) {
  const [showSql, setShowSql] = useState(false);
  const sqlButtonRef = useRef<HTMLButtonElement>(null);
  const closeSql = useCallback(() => {
    setShowSql(false);
    sqlButtonRef.current?.focus();
  }, []);
  const scalar = widget.data[0]?.[widget.value_field ?? "value"];
  const colSpan = widget.layout?.col_span === 3 ? "lg:col-span-3" : "lg:col-span-6";
  const minHeight = widget.chart_type === "kpi" ? "min-h-36" : "min-h-[360px]";

  let body: React.ReactNode;
  if (widget.data.length === 0) body = <EmptyResult />;
  else if (widget.chart_type === "kpi")
    body = (
      <div className="flex h-full items-end justify-between gap-4">
        <div className="min-w-0 truncate text-[clamp(2rem,4vw,3.5rem)] font-semibold leading-none text-[#17213b]">
          {formatValue(scalar, widget.number_format)}
        </div>
        <div className="mb-1 h-10 w-1 rounded-full bg-[#536be8]" />
      </div>
    );
  else if (widget.chart_type === "table") body = <DataTable widget={widget} />;
  else body = <EChart widget={widget} />;

  return (
    <article
      className={`${colSpan} ${minHeight} relative flex flex-col rounded-lg border border-[#e3e9f5] bg-white p-4 shadow-lg`}
    >
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold text-[#17213b]" title={widget.title}>
            {widget.title}
          </h3>
          {widget.description && (
            <p className="mt-1 truncate text-xs text-[#71809c]" title={widget.description}>
              {widget.description}
            </p>
          )}
        </div>
        {widget.sql && (
          <button
            aria-label="View SQL"
            className="rounded-md p-1.5 text-[#71809c] hover:bg-[#eef1ff] hover:text-[#536be8]"
            onClick={() => setShowSql(true)}
            ref={sqlButtonRef}
            type="button"
          >
            <Braces size={15} />
          </button>
        )}
      </header>

      <div className="mt-3 min-h-0 flex-1">{body}</div>

      {showSql && widget.sql && <SqlOverlay sql={widget.sql} onClose={closeSql} />}
    </article>
  );
}
