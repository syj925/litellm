import type { TierMetricUsage, TierModelLimit } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

export type TierMetric = TierMetricUsage["metric"];

export const TIER_METRICS: readonly TierMetric[] = ["rpm", "itpm", "otpm"];

export const TIER_METRIC_LABELS: Readonly<Record<TierMetric, string>> = {
  rpm: "Requests per minute",
  itpm: "Input tokens per minute (excluding cache reads)",
  otpm: "Output tokens per minute",
};

export const TIER_METRIC_SHORT_LABELS: Readonly<Record<TierMetric, string>> = {
  rpm: "RPM",
  itpm: "Input TPM",
  otpm: "Output TPM",
};

const compactFormatter = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const plainFormatter = new Intl.NumberFormat("en-US");

export const formatLimit = (value: number): string =>
  value >= 10_000 ? compactFormatter.format(value) : plainFormatter.format(value);

export const utilizationPercent = (bps: number): number => Math.min(100, Math.round(bps) / 100);

export const formatUtilization = (bps: number): string => {
  const percent = utilizationPercent(bps);
  return `${Number.isInteger(percent) ? percent : percent.toFixed(1)}%`;
};

export const utilizationTone = (bps: number): "ok" | "warn" | "full" => {
  if (bps >= 10_000) return "full";
  if (bps >= 8_000) return "warn";
  return "ok";
};

export const summarizeLimit = (limit: TierModelLimit | null | undefined): string => {
  if (limit == null) return "None";
  const parts = TIER_METRICS.flatMap((metric) => {
    const value = limit[metric];
    return value == null ? [] : [`${TIER_METRIC_SHORT_LABELS[metric]} ${formatLimit(value)}`];
  });
  return parts.length === 0 ? "None" : parts.join(" · ");
};
