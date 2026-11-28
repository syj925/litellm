import { describe, expect, it } from "vitest";

import type { RateLimitTier } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { EMPTY_LIMITS, buildTierBody, emptyTierFormValues, tierToFormValues, type TierFormValues } from "./tierForm";

const values = (overrides: Partial<TierFormValues>): TierFormValues => ({
  ...emptyTierFormValues,
  tierId: "tier-1",
  ...overrides,
});

describe("buildTierBody", () => {
  it("sends only the limits that were filled in, as numbers, and drops rows without a model or limits", () => {
    const result = buildTierBody(
      values({
        alias: " Tier 1 ",
        rows: [
          { model: "claude-opus", limits: { rpm: "50", itpm: "", otpm: "8000" } },
          { model: "claude-haiku", limits: EMPTY_LIMITS },
          { model: "", limits: EMPTY_LIMITS },
        ],
        defaults: { rpm: "5", itpm: "", otpm: "" },
      }),
    );

    expect(result).toEqual({
      kind: "valid",
      body: {
        tier_id: "tier-1",
        tier_alias: "Tier 1",
        description: null,
        model_limits: { "claude-opus": { rpm: 50, otpm: 8000 } },
        default_limits: { rpm: 5 },
      },
    });
  });

  it("sends no default limits when every default field is blank", () => {
    const result = buildTierBody(values({ rows: [] }));

    expect(result.kind === "valid" && result.body.default_limits).toBeNull();
  });

  it.each([
    ["a tier id with spaces", values({ tierId: "tier 1" }), "Tier ID"],
    ["a zero limit", values({ rows: [{ model: "m", limits: { rpm: "0", itpm: "", otpm: "" } }] }), "whole numbers"],
    ["a fractional limit", values({ defaults: { rpm: "1.5", itpm: "", otpm: "" } }), "whole numbers"],
    [
      "limits without a model",
      values({ rows: [{ model: " ", limits: { rpm: "x", itpm: "", otpm: "" } }] }),
      "model name",
    ],
    [
      "the same model twice",
      values({
        rows: [
          { model: "m", limits: { rpm: "1", itpm: "", otpm: "" } },
          { model: "m ", limits: { rpm: "2", itpm: "", otpm: "" } },
        ],
      }),
      "more than once",
    ],
  ])("rejects %s", (_, input, message) => {
    const result = buildTierBody(input);

    expect(result.kind).toBe("invalid");
    expect(result.kind === "invalid" && result.error).toContain(message);
  });
});

describe("tierToFormValues", () => {
  it("round-trips an existing tier back to the same request body", () => {
    const tier: RateLimitTier = {
      tier_id: "tier-2",
      tier_alias: "Tier 2",
      description: "Scale",
      model_limits: { "claude-opus": { rpm: 1000, itpm: 400000, otpm: null } },
      default_limits: { rpm: null, itpm: null, otpm: 20000 },
      created_at: "2026-11-28T00:00:00Z",
      created_by: "admin",
      updated_at: "2026-11-28T00:00:00Z",
      updated_by: "admin",
    };

    expect(buildTierBody(tierToFormValues(tier))).toEqual({
      kind: "valid",
      body: {
        tier_id: "tier-2",
        tier_alias: "Tier 2",
        description: "Scale",
        model_limits: { "claude-opus": { rpm: 1000, itpm: 400000 } },
        default_limits: { otpm: 20000 },
      },
    });
  });
});
