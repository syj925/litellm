import type { ModelTierUsage, TierModelLimit } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { TIER_METRIC_SHORT_LABELS, formatLimit, type TierMetric } from "./rateLimitDisplay";
import { EMPTY_LIMITS, type LimitInputs, parseLimits } from "./tierForm";

export interface EditableMetric {
  readonly metric: TierMetric;
  readonly tierLimit: number;
}

export type ModelLimitsResult =
  | { readonly kind: "valid"; readonly limits: TierModelLimit | null }
  | { readonly kind: "invalid"; readonly error: string };

export const editableMetrics = (model: ModelTierUsage): readonly EditableMetric[] =>
  model.metrics.flatMap((usage) =>
    usage.tier_limit === null ? [] : [{ metric: usage.metric, tierLimit: usage.tier_limit }],
  );

export const initialLimitInputs = (model: ModelTierUsage): LimitInputs =>
  model.metrics.reduce<LimitInputs>(
    (inputs, usage) =>
      usage.tier_limit !== null && usage.limit < usage.tier_limit
        ? { ...inputs, [usage.metric]: String(usage.limit) }
        : inputs,
    EMPTY_LIMITS,
  );

export const buildModelLimits = (inputs: LimitInputs, model: ModelTierUsage): ModelLimitsResult => {
  const parsed = parseLimits(inputs);
  if (parsed.kind === "bad") return { kind: "invalid", error: "Limits must be whole numbers greater than zero" };
  if (parsed.limit === null) return { kind: "valid", limits: null };
  const requested = parsed.limit;
  const tooHigh = editableMetrics(model).find(({ metric, tierLimit }) => (requested[metric] ?? 0) > tierLimit);
  if (tooHigh !== undefined) {
    return {
      kind: "invalid",
      error: `${TIER_METRIC_SHORT_LABELS[tooHigh.metric]} can be at most ${formatLimit(tooHigh.tierLimit)}, the tier's limit`,
    };
  }
  return { kind: "valid", limits: requested };
};
