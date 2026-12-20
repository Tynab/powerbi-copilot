import type { NumberFormat } from "@/lib/types";

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const integer = new Intl.NumberFormat("en", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("en", { maximumFractionDigits: 2 });
const currency = new Intl.NumberFormat("en", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

export function formatValue(value: unknown, format: NumberFormat = "number"): string {
  if (value === null || value === undefined || value === "") return "-";
  const number = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(number)) return String(value);
  switch (format) {
    case "compact":
      return compact.format(number);
    case "integer":
      return integer.format(number);
    case "percent":
      return `${number.toFixed(1)}%`;
    case "currency":
      return currency.format(number);
    case "decimal":
    case "number":
    default:
      return decimal.format(number);
  }
}

export function humanize(field: string): string {
  return field.replaceAll("_", " ");
}

export function formatCell(value: unknown): string {
  if (value === null || value === undefined) return "-";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
