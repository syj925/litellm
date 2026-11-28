import { describe, expect, it } from "vitest";

import type { OrganizationTierUsage } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { matchesModelSearch, tierProgress } from "./tierProgress";

const usage = (lifetime_spend: number, next_tier: OrganizationTierUsage["next_tier"]): OrganizationTierUsage => ({
  organization_id: "org-a",
  tier: null,
  models: [],
  lifetime_spend,
  next_tier,
  can_edit_limits: false,
});

describe("tierProgress", () => {
  it("reports how much spend is left to reach the next tier", () => {
    expect(tierProgress(usage(40, { tier_id: "tier-2", tier_alias: "Tier 2", min_lifetime_spend: 100 }))).toEqual({
      nextTierName: "Tier 2",
      threshold: 100,
      remaining: 60,
      percent: 40,
    });
  });

  it("caps at a full bar and never shows negative remaining spend", () => {
    expect(tierProgress(usage(250, { tier_id: "tier-2", tier_alias: null, min_lifetime_spend: 100 }))).toMatchObject({
      nextTierName: "tier-2",
      remaining: 0,
      percent: 100,
    });
  });

  it("has nothing to show without a next tier", () => {
    expect(tierProgress(usage(10, null))).toBeNull();
  });
});

describe("matchesModelSearch", () => {
  it("matches any part of the model name regardless of case", () => {
    const model = { model: "claude-Opus-5-5", uses_default_limits: false, metrics: [] };
    expect(matchesModelSearch(model, " opus ")).toBe(true);
    expect(matchesModelSearch(model, "sonnet")).toBe(false);
  });
});
