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
  it("shows the organization's tier limits to an admin who cannot reassign it", () => {
    vi.mocked(useOrganizationTierUsage).mockReturnValue(
      usageResult({
        organization_id: "org-a",
        tier: TIER,
        models: [
          {
            model: "claude-opus",
            uses_default_limits: false,
            metrics: [{ metric: "rpm", limit: 50, tier_limit: 50, peak_utilization_bps: 5_000, peak_used: 25 }],
          },
        ],
        lifetime_spend: 0,
        next_tier: null,
        can_edit_limits: false,
      }),
    );

    render(<OrgRateLimitsPanel organizationId="org-a" canAssignTier={false} />);

    expect(screen.getByText("Tier 1")).toBeInTheDocument();
    expect(screen.getByText("claude-opus")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Rate limit tier" })).not.toBeInTheDocument();
  });

  it("says no tier limits apply when the organization has no tier, and lets an admin pick one", () => {
    vi.mocked(useOrganizationTierUsage).mockReturnValue(
      usageResult({
        organization_id: "org-a",
        tier: null,
        models: [],
        lifetime_spend: 0,
        next_tier: null,
        can_edit_limits: true,
      }),
    );

    render(<OrgRateLimitsPanel organizationId="org-a" canAssignTier />);

    expect(screen.getByText(/not on a rate-limit tier/)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Rate limit tier" })).toHaveTextContent("No tier");
  });
});
