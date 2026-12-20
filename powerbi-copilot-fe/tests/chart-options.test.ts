import { describe, expect, it } from "vitest";

import { chartOption } from "@/lib/chart-options";
import type { Widget } from "@/lib/types";

function widget(overrides: Partial<Widget>): Widget {
  return {
    id: "w1",
    title: "Revenue",
    description: "",
    chart_type: "bar",
    data: [],
    y_fields: [],
    number_format: "compact",
    layout: { col_span: 6, row_span: 2 },
    ...overrides,
  };
}

type Series = { type: string; data: unknown[]; name?: string; areaStyle?: unknown };

describe("chartOption", () => {
  it("builds one bar series per y field", () => {
    const option = chartOption(
      widget({
        x_field: "region",
        y_fields: ["revenue", "orders"],
        data: [
          { region: "North", revenue: 10, orders: 2 },
          { region: "South", revenue: "5.5", orders: null },
        ],
      }),
    );
    const series = option.series as Series[];
    expect(series).toHaveLength(2);
    expect(series[0]).toMatchObject({ type: "bar", name: "revenue", data: [10, 5.5] });
    // A missing value stays a gap rather than becoming 0.
    expect(series[1].data).toEqual([2, null]);
    expect((option.xAxis as { data: string[] }).data).toEqual(["North", "South"]);
    expect(option.legend).toBeDefined();
  });

  it("renders area charts as filled lines", () => {
    const option = chartOption(
      widget({ chart_type: "area", x_field: "month", y_fields: ["total"], data: [{ month: "2026-01", total: 3 }] }),
    );
    const [series] = option.series as Series[];
    expect(series.type).toBe("line");
    expect(series.areaStyle).toBeDefined();
  });

  it("maps pie slices from x and the first y field", () => {
    const option = chartOption(
      widget({
        chart_type: "pie",
        x_field: "segment",
        y_fields: ["share"],
        data: [
          { segment: "A", share: 60 },
          { segment: "B", share: "bad" },
        ],
      }),
    );
    const [series] = option.series as Series[];
    expect(series.data).toEqual([
      { name: "A", value: 60 },
      { name: "B", value: 0 },
    ]);
  });

  it("drops scatter points that are not numeric", () => {
    const option = chartOption(
      widget({
        chart_type: "scatter",
        x_field: "price",
        y_fields: ["units"],
        data: [
          { price: 1, units: 10 },
          { price: "n/a", units: 3 },
        ],
      }),
    );
    const [series] = option.series as Series[];
    expect(series.data).toEqual([[1, 10]]);
  });

  it("falls back to value_field when y_fields is empty", () => {
    const option = chartOption(widget({ x_field: "day", value_field: "value", data: [{ day: "Mon", value: 4 }] }));
    const [series] = option.series as Series[];
    expect(series.data).toEqual([4]);
  });
});
