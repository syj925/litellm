import { describe, expect, it } from "vitest";

import { EMPTY_DAILY_ACTIVITY_METADATA } from "@/components/UsagePage/dailyActivityApi";

import { cacheAnalysisStats } from "./cacheAnalysisStats";

const metadata = (overrides: Partial<typeof EMPTY_DAILY_ACTIVITY_METADATA>) => ({
  ...EMPTY_DAILY_ACTIVITY_METADATA,
  ...overrides,
});

describe("cacheAnalysisStats", () => {
  it("reports cache reads as a share of all input tokens, ignoring cache writes", () => {
    const totals = {
      total_prompt_tokens: 4_000,
      total_cache_read_input_tokens: 1_000,
      total_cache_creation_input_tokens: 2_000,
      total_prompt_caching_savings_spend: 1.25,
    };
    const stats = cacheAnalysisStats(metadata(totals));

    expect(stats).toEqual({ cachedInputTokens: 1_000, cachedShare: 0.25, estimatedSavings: 1.25 });
  });

  it("leaves the share undefined when no input tokens were sent", () => {
    expect(cacheAnalysisStats(EMPTY_DAILY_ACTIVITY_METADATA).cachedShare).toBeNull();
  });

  it("keeps a net loss from cache-write premiums negative", () => {
    const stats = cacheAnalysisStats(metadata({ total_prompt_tokens: 100, total_prompt_caching_savings_spend: -0.5 }));

    expect(stats.estimatedSavings).toBe(-0.5);
  });
});
