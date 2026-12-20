"use client";

import * as echarts from "echarts";
import { Braces, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { chartOption } from "@/lib/chart-options";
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

  return <div ref={ref} className="h-full min-h-64 w-full" role="img" aria-label={widget.title} />;
}

function DataTable({ widget }: { widget: Widget }) {
  const columns = Object.keys(widget.data[0] ?? {});
  return (
    <div className="scrollbar-thin h-full max-h-[420px] overflow-auto rounded-md border border-[#283142]">
      <table className="w-full border-collapse text-left text-xs">
        <thead className="sticky top-0 bg-[#1b2230] text-[10px] uppercase text-[#8d98a8]">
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
            <tr className="border-t border-[#283142] text-[#d1d7e2]" key={index}>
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
    <div className="grid h-full min-h-24 place-items-center text-xs text-[#8d98a8]">
      The query returned no rows.
    </div>
  );
}

export function ChartWidget({ widget }: { widget: Widget }) {
  const [showSql, setShowSql] = useState(false);
  const scalar = widget.data[0]?.[widget.value_field ?? "value"];
  const colSpan = widget.layout?.col_span === 3 ? "lg:col-span-3" : "lg:col-span-6";
  const minHeight = widget.chart_type === "kpi" ? "min-h-36" : "min-h-[360px]";

  let body: React.ReactNode;
  if (widget.data.length === 0) body = <EmptyResult />;
  else if (widget.chart_type === "kpi")
    body = (
      <div className="flex h-full items-end justify-between gap-4">
        <div className="min-w-0 truncate text-[clamp(2rem,4vw,3.5rem)] font-semibold leading-none text-white">
          {formatValue(scalar, widget.number_format)}
        </div>
        <div className="mb-1 h-10 w-1 rounded-full bg-[#536be8]" />
      </div>
    );
  else if (widget.chart_type === "table") body = <DataTable widget={widget} />;
  else body = <EChart widget={widget} />;

  return (
    <article
      className={`${colSpan} ${minHeight} relative flex flex-col rounded-lg border border-[#2d3544] bg-[#151922] p-4 shadow-lg`}
    >
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold text-white" title={widget.title}>
            {widget.title}
          </h3>
          {widget.description && (
            <p className="mt-1 truncate text-xs text-[#8d98a8]" title={widget.description}>
              {widget.description}
            </p>
          )}
        </div>
        {widget.sql && (
          <button
            aria-label="View SQL"
            className="rounded-md p-1.5 text-[#748092] hover:bg-[#263041] hover:text-[#536be8]"
            onClick={() => setShowSql(true)}
            type="button"
          >
            <Braces size={15} />
          </button>
        )}
      </header>

      <div className="mt-3 min-h-0 flex-1">{body}</div>

      {showSql && (
        <div className="absolute inset-0 z-10 flex flex-col rounded-lg border border-[#3d485d] bg-[#0f131a]/95 p-4 backdrop-blur">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#536be8]">Generated SQL</span>
            <button
              aria-label="Close SQL"
              className="rounded-md p-1 hover:bg-[#263041]"
              onClick={() => setShowSql(false)}
              type="button"
            >
              <X size={16} />
            </button>
          </div>
          <pre className="scrollbar-thin mt-3 min-h-0 flex-1 overflow-auto whitespace-pre-wrap rounded-md border border-[#2d3544] bg-[#090d13] p-3 text-[11px] leading-5 text-[#cbd3de]">
            {widget.sql}
          </pre>
        </div>
      )}
    </article>
  );
}
