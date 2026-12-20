import { describe, expect, it } from "vitest";

import { formatCell, formatValue, humanize } from "@/lib/format";

describe("formatValue", () => {
  it("formats every number style", () => {
    expect(formatValue(1234567, "compact")).toBe("1.2M");
    expect(formatValue(1234.567, "integer")).toBe("1,235");
    expect(formatValue(1234.567, "decimal")).toBe("1,234.57");
    expect(formatValue(12.345, "percent")).toBe("12.3%");
    expect(formatValue(1500, "currency")).toBe("$1,500");
    expect(formatValue("42.5")).toBe("42.5");
  });

  it("shows a dash for empty values instead of 0", () => {
    expect(formatValue(null)).toBe("-");
    expect(formatValue(undefined)).toBe("-");
    expect(formatValue("")).toBe("-");
  });

  it("keeps non-numeric text as is", () => {
    expect(formatValue("North")).toBe("North");
  });
});

describe("helpers", () => {
  it("humanizes field names", () => {
    expect(humanize("total_revenue")).toBe("total revenue");
  });

  it("formats table cells", () => {
    expect(formatCell(null)).toBe("-");
    expect(formatCell({ a: 1 })).toBe('{"a":1}');
    expect(formatCell(0)).toBe("0");
  });
});
