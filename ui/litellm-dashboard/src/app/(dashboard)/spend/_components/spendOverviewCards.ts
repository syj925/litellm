import type {
  ModelTierUsage,
  OrganizationTierUsage,
  TierMetricUsage,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import {
  formatCompact,
  formatUsd,
  type OverviewTotals,
} from "@/app/(dashboard)/usage/_components/components/overview/overviewData";
import type { UserInfoV2Response } from "@/components/networking";
import { TIER_METRIC_SHORT_LABELS, formatUtilization } from "@/components/rate_limit_tiers/rateLimitDisplay";
import { formatBudgetReset } from "@/utils/budgetUtils";
import { budgetLimit } from "@/app/(dashboard)/spend-limits/_components/spendLimitRows";
import { type SpendBudget, spendBudgetHint } from "@/app/(dashboard)/usage/_components/components/overview/spendBudget";

export type CardSummary = Readonly<{ value: string; hint: string }>;

export type BudgetMeter = Readonly<{ percentUsed: number; tone: "default" | "warning" | "over" }>;

export type CostSummary = CardSummary & Readonly<{ meter: BudgetMeter | null }>;

const budgetMeter = (spend: number, maxBudget: number): BudgetMeter => {
  const limit = budgetLimit(spend, maxBudget);
  return limit.kind === "max"
    ? { percentUsed: limit.percentUsed, tone: limit.tone }
    : { percentUsed: 0, tone: "default" };
};

export const costSummary = (
  user: Pick<UserInfoV2Response, "spend" | "budget_reset_at">,
  budget: SpendBudget,
): CostSummary => {
  const value = formatUsd(user.spend);
  switch (budget.kind) {
    case "none":
      return { value, hint: "No limit set", meter: null };
    case "organization":
      return { value, hint: spendBudgetHint(budget), meter: budgetMeter(budget.spend, budget.maxBudget) };
    case "user": {
      const resetsOn = formatBudgetReset(user.budget_reset_at);
      const limit = `of ${formatUsd(budget.maxBudget)} limit`;
      return {
        value,
        hint: resetsOn === null ? limit : `${limit}, resets ${resetsOn}`,
        meter: budgetMeter(user.spend, budget.maxBudget),
      };
    }
  }
};

export const usageSummary = (totals: Pick<OverviewTotals, "requests" | "tokens">): CardSummary => ({
  value: `${formatCompact(totals.requests)} ${totals.requests === 1 ? "request" : "requests"}`,
  hint: `${formatCompact(totals.tokens)} tokens`,
});

export type PeakUtilization = Readonly<{ model: string; metric: TierMetricUsage["metric"]; bps: number }>;

const modelPeaks = (model: ModelTierUsage): readonly PeakUtilization[] =>
  model.metrics.map((usage) => ({ model: model.model, metric: usage.metric, bps: usage.peak_utilization_bps }));

export const highestPeak = (models: readonly ModelTierUsage[]): PeakUtilization | null =>
  models
    .flatMap(modelPeaks)
    .reduce<PeakUtilization | null>((top, peak) => (top === null || peak.bps > top.bps ? peak : top), null);

const NO_TIER: CardSummary = { value: "No tier", hint: "No tier limits apply to you" };

export const rateLimitSummary = (usage: Pick<OrganizationTierUsage, "tier" | "models"> | null): CardSummary => {
  if (usage === null || usage.tier === null) return NO_TIER;
  const peak = highestPeak(usage.models);
  return {
    value: usage.tier.tier_alias || usage.tier.tier_id,
    hint:
      peak === null
        ? "No model limits yet"
        : `Peak ${formatUtilization(peak.bps)} of ${TIER_METRIC_SHORT_LABELS[peak.metric]} on ${peak.model}`,
  };
};

const percentFormatter = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });

export const cacheSummary = (totals: Pick<OverviewTotals, "inputTokens" | "cacheReadTokens">): CardSummary => {
  if (totals.inputTokens <= 0) return { value: "No input yet", hint: "No input tokens to analyze" };
  return {
    value: percentFormatter.format(totals.cacheReadTokens / totals.inputTokens),
    hint: `${formatCompact(totals.cacheReadTokens)} of ${formatCompact(totals.inputTokens)} input tokens from cache`,
  };
};
