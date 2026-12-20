import type { EChartsOption, SeriesOption, TooltipComponentOption } from "echarts";

import { formatValue, humanize } from "@/lib/format";
import type { Widget } from "@/lib/types";

export const palette = ["#536be8", "#63d5ca", "#f2a94c", "#ff8c7a", "#b892ff", "#8dd87e"];

function toNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const number = typeof value === "number" ? value : Number(value);
  return Number.isFinite(number) ? number : null;
}

function axis<T extends "category" | "value">(type: T, name: string) {
  return {
    type,
    name: humanize(name),
    nameTextStyle: { color: "#748092", fontSize: 10 },
    axisLine: { lineStyle: { color: "#d5dcea" } },
    axisTick: { show: false },
    axisLabel: { color: "#71809c", fontSize: 10 },
    splitLine: { lineStyle: { color: "#e8edf7", type: "dashed" as const } },
  };
}

type Line = { name: string; data: (number | null)[] };

/**
 * Turn rows into category labels and series.
 *
 * Without series_field every y field is one series. With series_field the rows
 * are pivoted: (month, channel, revenue) becomes one series per channel, with
 * the distinct months, in their original order, on the x axis.
 */
export function buildSeries(widget: Widget, xField: string, yFields: string[]): { labels: string[]; series: Line[] } {
  const seriesField = widget.series_field;
  if (!seriesField) {
    return {
      labels: widget.data.map((row) => String(row[xField] ?? "")),
      series: yFields.map((field) => ({ name: humanize(field), data: widget.data.map((row) => toNumber(row[field])) })),
    };
  }

  const valueField = yFields[0] ?? "";
  const labels: string[] = [];
  const labelIndex = new Map<string, number>();
  const groups = new Map<string, Map<number, number | null>>();
  for (const row of widget.data) {
    const label = String(row[xField] ?? "");
    if (!labelIndex.has(label)) {
      labelIndex.set(label, labels.length);
      labels.push(label);
    }
    const group = String(row[seriesField] ?? "-");
    const values = groups.get(group) ?? new Map<number, number | null>();
    values.set(labelIndex.get(label) ?? 0, toNumber(row[valueField]));
    groups.set(group, values);
  }
  const series = [...groups.entries()].map(([name, values]) => ({
    name,
    data: labels.map((_, index) => values.get(index) ?? null),
  }));
  return { labels, series };
}

/** Build the ECharts option for a non-KPI, non-table widget. */
export function chartOption(widget: Widget): EChartsOption {
  const xField = widget.x_field ?? "";
  const yFields = widget.y_fields?.length ? widget.y_fields : widget.value_field ? [widget.value_field] : [];
  const valueFormatter = (value: unknown) => formatValue(value, widget.number_format);
  const common: EChartsOption = {
    color: palette,
    backgroundColor: "transparent",
    textStyle: { color: "#71809c", fontFamily: "Inter, system-ui, sans-serif" },
    tooltip: {
      trigger: widget.chart_type === "pie" || widget.chart_type === "scatter" ? "item" : "axis",
      valueFormatter: valueFormatter as TooltipComponentOption["valueFormatter"],
    },
    grid: { left: 56, right: 18, top: yFields.length > 1 ? 32 : 22, bottom: 48, containLabel: false },
  };

  if (widget.chart_type === "pie") {
    const valueField = yFields[0] ?? "";
    return {
      ...common,
      legend: { bottom: 0, type: "scroll", textStyle: { color: "#71809c", fontSize: 10 } },
      series: [
        {
          type: "pie",
          radius: ["42%", "68%"],
          center: ["50%", "43%"],
          label: { show: false },
          itemStyle: { borderColor: "#ffffff", borderWidth: 2, borderRadius: 4 },
          data: widget.data.map((row) => ({ name: String(row[xField] ?? "-"), value: toNumber(row[valueField]) ?? 0 })),
        },
      ],
    };
  }

  if (widget.chart_type === "scatter") {
    const valueField = yFields[0] ?? "";
    return {
      ...common,
      xAxis: axis("value", xField),
      yAxis: axis("value", valueField),
      series: [
        {
          type: "scatter",
          symbolSize: 9,
          data: widget.data
            .map((row) => [toNumber(row[xField]), toNumber(row[valueField])])
            .filter((point): point is [number, number] => point[0] !== null && point[1] !== null),
        },
      ],
    };
  }

  const seriesType = widget.chart_type === "bar" ? "bar" : "line";
  const lines = buildSeries(widget, xField, yFields);
  const series: SeriesOption[] = lines.series.map((line, index) => ({
    name: line.name,
    type: seriesType,
    // null keeps gaps visible instead of drawing a fake zero.
    data: line.data,
    smooth: widget.chart_type === "line" || widget.chart_type === "area",
    areaStyle: widget.chart_type === "area" ? { opacity: 0.18 } : undefined,
    symbolSize: 6,
    showSymbol: lines.labels.length < 30,
    itemStyle: { borderRadius: widget.chart_type === "bar" ? [4, 4, 0, 0] : 0 },
    color: palette[index % palette.length],
  })) as SeriesOption[];

  return {
    ...common,
    grid: { left: 56, right: 18, top: series.length > 1 ? 32 : 22, bottom: 48, containLabel: false },
    legend: series.length > 1 ? { top: 0, type: "scroll", textStyle: { color: "#71809c", fontSize: 10 } } : undefined,
    xAxis: {
      ...axis("category", xField),
      data: lines.labels,
      axisLabel: { color: "#71809c", fontSize: 10, rotate: lines.labels.some((label) => label.length > 12) ? 25 : 0 },
    },
    yAxis: { ...axis("value", ""), axisLabel: { color: "#71809c", fontSize: 10, formatter: (value: number) => formatValue(value, "compact") } },
    series,
  };
}
