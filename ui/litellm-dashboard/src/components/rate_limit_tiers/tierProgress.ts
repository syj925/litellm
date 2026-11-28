import type { ModelTierUsage, OrganizationTierUsage } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

export interface TierProgress {
  readonly nextTierName: string;
  readonly threshold: number;
  readonly remaining: number;
  readonly percent: number;
}

export const tierProgress = (usage: OrganizationTierUsage): TierProgress | null => {
  const next = usage.next_tier;
  if (next == null) return null;
  const threshold = next.min_lifetime_spend;
  return {
    nextTierName: next.tier_alias || next.tier_id,
    threshold,
    remaining: Math.max(0, threshold - usage.lifetime_spend),
    percent: threshold <= 0 ? 100 : Math.min(100, Math.round((usage.lifetime_spend / threshold) * 100)),
  };
};

export const matchesModelSearch = (model: ModelTierUsage, search: string): boolean =>
  model.model.toLowerCase().includes(search.trim().toLowerCase());
