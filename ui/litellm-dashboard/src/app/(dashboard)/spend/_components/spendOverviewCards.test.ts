import { describe, expect, it } from "vitest";

import type { ModelTierUsage, RateLimitTier } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { userSpendBudget } from "@/app/(dashboard)/usage/_components/components/overview/spendBudget";

import { cacheSummary, costSummary, highestPeak, rateLimitSummary, usageSummary } from "./spendOverviewCards";

const metric = (name: "rpm" | "itpm" | "otpm", bps: number) => ({
  metric: name,
  limit: 1000,
  peak_used: bps / 10,
  peak_utilization_bps: bps,
  tier_limit: 1000,
});

const model = (name: string, metrics: ModelTierUsage["metrics"]): ModelTierUsage => ({
  model: name,
  metrics,
  uses_default_limits: false,
});

const TIER = { tier_id: "tier-2", tier_alias: "Scale" } as RateLimitTier;

describe("costSummary", () => {
  it("shows spend with no meter when the user has no max budget", () => {
    expect(costSummary({ spend: 12.5, budget_reset_at: null }, userSpendBudget(null))).toEqual({
      value: "$12.50",
      hint: "No limit set",
      meter: null,
    });
  });

  it("shows the limit, the reset date and how much of the budget is used", () => {
    expect(costSummary({ spend: 85, budget_reset_at: "2026-12-01T12:00:00Z" }, userSpendBudget(100))).toEqual({
      value: "$85.00",
      hint: "of $100.00 limit, resets Dec 1, 2026",
      meter: { percentUsed: 85, tone: "warning" },
    });
  });

  it("leaves the reset date out when the budget never resets", () => {
    expect(costSummary({ spend: 10, budget_reset_at: null }, userSpendBudget(100))).toMatchObject({
      hint: "of $100.00 limit",
      meter: { percentUsed: 10, tone: "default" },
    });
  });

  it("caps the meter at full when spend passes the budget", () => {
    expect(costSummary({ spend: 150, budget_reset_at: null }, userSpendBudget(100)).meter).toEqual({
      percentUsed: 100,
      tone: "over",
    });
  });

  it("measures the organization's spend against its budget when the organization's budget applies", () => {
    expect(
      costSummary(
        { spend: 1, budget_reset_at: "2026-12-01T12:00:00Z" },
        { kind: "organization", spend: 5, maxBudget: 10 },
      ),
    ).toEqual({
      value: "$1.00",
      hint: "$5.00 of $10.00 organization budget",
      meter: { percentUsed: 50, tone: "default" },
    });
  });

  it("treats a zero budget as already used up", () => {
    expect(costSummary({ spend: 0, budget_reset_at: null }, userSpendBudget(0)).meter).toEqual({
      percentUsed: 100,
      tone: "over",
    });
  });
});

describe("usageSummary", () => {
  it("reports zero usage", () => {
    expect(usageSummary({ requests: 0, tokens: 0 })).toEqual({ value: "0 requests", hint: "0 tokens" });
  });

  it("uses the singular for one request and compacts large token counts", () => {
    expect(usageSummary({ requests: 1, tokens: 1_234_567 })).toEqual({ value: "1 request", hint: "1.2M tokens" });
  });
});

describe("highestPeak", () => {
  it("picks the highest utilization across every model and metric", () => {
    const models = [
      model("gpt-small", [metric("rpm", 9000), metric("itpm", 1000)]),
      model("gpt-large", [metric("rpm", 2000), metric("otpm", 9500)]),
    ];
    expect(highestPeak(models)).toEqual({ model: "gpt-large", metric: "otpm", bps: 9500 });
  });

  it("returns null when no model carries a limit", () => {
    expect(highestPeak([model("gpt-small", [])])).toBeNull();
  });
});

describe("rateLimitSummary", () => {
  it("shows no tier when the user has no organization", () => {
    expect(rateLimitSummary(null).value).toBe("No tier");
  });

  it("shows no tier when the organization is not on one", () => {
    expect(rateLimitSummary({ tier: null, models: [model("gpt-small", [metric("rpm", 9000)])] }).value).toBe("No tier");
  });

  it("names the tier and its highest peak", () => {
    const usage = { tier: TIER, models: [model("gpt-small", [metric("rpm", 4250), metric("itpm", 8125)])] };
    expect(rateLimitSummary(usage)).toEqual({ value: "Scale", hint: "Peak 81.3% of Input TPM on gpt-small" });
  });

  it("falls back to the tier id when the tier has no alias", () => {
    expect(rateLimitSummary({ tier: { ...TIER, tier_alias: null }, models: [] })).toEqual({
      value: "tier-2",
      hint: "No model limits yet",
    });
  });
});

describe("cacheSummary", () => {
  it("does not divide by zero when there were no input tokens", () => {
    expect(cacheSummary({ inputTokens: 0, cacheReadTokens: 0 })).toEqual({
      value: "No input yet",
      hint: "No input tokens to analyze",
    });
  });

  it("reports the share of input tokens read from cache", () => {
    expect(cacheSummary({ inputTokens: 4_000_000, cacheReadTokens: 1_000_000 })).toEqual({
      value: "25%",
      hint: "1M of 4M input tokens from cache",
    });
  });

  it("shows zero when nothing came from cache", () => {
    expect(cacheSummary({ inputTokens: 500, cacheReadTokens: 0 }).value).toBe("0%");
  });
});
