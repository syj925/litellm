import { describe, expect, it } from "vitest";

import type { ModelTierUsage } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { buildModelLimits, editableMetrics, initialLimitInputs } from "./modelLimitsForm";

const OPUS: ModelTierUsage = {
  model: "claude-opus",
  uses_default_limits: false,
  metrics: [
    { metric: "rpm", limit: 10, tier_limit: 50, peak_utilization_bps: 0, peak_used: 0 },
    { metric: "otpm", limit: 80_000, tier_limit: 80_000, peak_utilization_bps: 0, peak_used: 0 },
  ],
};

describe("model limit editing", () => {
  it("offers only the limits the tier sets, prefilled where the organization already lowered them", () => {
    expect(editableMetrics(OPUS).map((entry) => entry.metric)).toEqual(["rpm", "otpm"]);
    expect(initialLimitInputs(OPUS)).toEqual({ rpm: "10", itpm: "", otpm: "" });
  });

  it("accepts limits at or below the tier", () => {
    expect(buildModelLimits({ rpm: "50", itpm: "", otpm: "1000" }, OPUS)).toEqual({
      kind: "valid",
      limits: { rpm: 50, otpm: 1000 },
    });
  });

  it("treats all-empty fields as going back to the tier limits", () => {
    expect(buildModelLimits({ rpm: "", itpm: "", otpm: "" }, OPUS)).toEqual({ kind: "valid", limits: null });
  });

  it("refuses a limit above the tier and names the ceiling", () => {
    expect(buildModelLimits({ rpm: "51", itpm: "", otpm: "" }, OPUS)).toEqual({
      kind: "invalid",
      error: "RPM can be at most 50, the tier's limit",
    });
    expect(buildModelLimits({ rpm: "-1", itpm: "", otpm: "" }, OPUS).kind).toBe("invalid");
  });
});
