import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  type OrganizationTierUsage,
  useAssignRateLimitTier,
  useOrganizationTierUsage,
  useRateLimitTiers,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { OrgRateLimitsPanel } from "./OrgRateLimitsPanel";

vi.mock("@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers", () => ({
  useOrganizationTierUsage: vi.fn(),
  useRateLimitTiers: vi.fn(),
  useAssignRateLimitTier: vi.fn(),
}));

const TIER = {
  tier_id: "tier-1",
  tier_alias: "Tier 1",
  description: null,
  model_limits: { "claude-opus": { rpm: 50, itpm: 500_000, otpm: 80_000 } },
  default_limits: { rpm: 5, itpm: null, otpm: null },
  created_at: "2026-11-28T00:00:00Z",
  created_by: "admin",
  updated_at: "2026-11-28T00:00:00Z",
  updated_by: "admin",
};

const usageResult = (data: OrganizationTierUsage) =>
  ({ isPending: false, isError: false, data }) as unknown as ReturnType<typeof useOrganizationTierUsage>;

beforeEach(() => {
  vi.mocked(useRateLimitTiers).mockReturnValue({ data: [TIER] } as unknown as ReturnType<typeof useRateLimitTiers>);
  vi.mocked(useAssignRateLimitTier).mockReturnValue({ mutate: vi.fn(), isPending: false } as unknown as ReturnType<
    typeof useAssignRateLimitTier
  >);
});

describe("OrgRateLimitsPanel", () => {
  it("shows each tier limit with its peak utilization and the usage at that peak", () => {
    vi.mocked(useOrganizationTierUsage).mockReturnValue(
      usageResult({
        organization_id: "org-a",
        tier: TIER,
        models: [
          {
            model: "claude-opus",
            uses_default_limits: false,
            metrics: [
              { metric: "rpm", limit: 50, peak_utilization_bps: 5_000, peak_used: 25 },
              { metric: "otpm", limit: 80_000, peak_utilization_bps: 10_000, peak_used: 80_000 },
            ],
          },
          {
            model: "unlisted-model",
            uses_default_limits: true,
            metrics: [{ metric: "rpm", limit: 5, peak_utilization_bps: 0, peak_used: 0 }],
          },
        ],
      }),
    );

    render(<OrgRateLimitsPanel organizationId="org-a" canAssignTier={false} />);

    expect(screen.getByText("Tier 1")).toBeInTheDocument();
    const outputMeter = screen.getAllByRole("meter", { name: "Output tokens per minute peak utilization" })[0];
    expect(outputMeter).toHaveAttribute("aria-valuenow", "100");
    expect(screen.getByText("50%")).toBeInTheDocument();
    expect(
      screen.getByText((_, element) => element?.tagName === "SPAN" && element.textContent === "80K / 80K"),
    ).toBeInTheDocument();
    expect(
      screen.getByText((_, element) => element?.tagName === "SPAN" && element.textContent === "25 / 50"),
    ).toBeInTheDocument();
    expect(screen.getByText("Default limits")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Rate limit tier" })).not.toBeInTheDocument();
  });

  it("says no tier limits apply when the organization has no tier, and lets an admin pick one", () => {
    vi.mocked(useOrganizationTierUsage).mockReturnValue(
      usageResult({ organization_id: "org-a", tier: null, models: [] }),
    );

    render(<OrgRateLimitsPanel organizationId="org-a" canAssignTier />);

    expect(screen.getByText(/not on a rate-limit tier/)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Rate limit tier" })).toHaveTextContent("No tier");
  });
});
