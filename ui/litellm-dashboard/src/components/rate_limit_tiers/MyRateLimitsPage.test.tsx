import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  type OrganizationTierUsage,
  useMyRateLimitOrganizations,
  useOrganizationTierUsage,
  useSetOrganizationModelLimits,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { MyRateLimitsPage } from "./MyRateLimitsPage";

vi.mock("@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers", () => ({
  useMyRateLimitOrganizations: vi.fn(),
  useOrganizationTierUsage: vi.fn(),
  useSetOrganizationModelLimits: vi.fn(),
}));

const TIER = {
  tier_id: "tier-1",
  tier_alias: "Tier 1",
  description: null,
  model_limits: {},
  default_limits: null,
  min_lifetime_spend: 0,
  created_at: "2026-11-28T00:00:00Z",
  created_by: "admin",
  updated_at: "2026-11-28T00:00:00Z",
  updated_by: "admin",
};

const usage = (overrides: Partial<OrganizationTierUsage>): OrganizationTierUsage => ({
  organization_id: "org-a",
  tier: TIER,
  models: [
    {
      model: "claude-opus",
      uses_default_limits: false,
      metrics: [{ metric: "rpm", limit: 50, tier_limit: 50, peak_utilization_bps: 0, peak_used: 0 }],
    },
  ],
  lifetime_spend: 40,
  next_tier: { tier_id: "tier-2", tier_alias: "Tier 2", min_lifetime_spend: 100 },
  can_edit_limits: false,
  ...overrides,
});

const mockUsage = (data: OrganizationTierUsage) =>
  vi
    .mocked(useOrganizationTierUsage)
    .mockReturnValue({ isPending: false, isError: false, data } as unknown as ReturnType<
      typeof useOrganizationTierUsage
    >);

beforeEach(() => {
  vi.mocked(useMyRateLimitOrganizations).mockReturnValue({
    isPending: false,
    data: [{ organization_id: "org-a", organization_alias: "Acme", can_edit_limits: false }],
  } as unknown as ReturnType<typeof useMyRateLimitOrganizations>);
  vi.mocked(useSetOrganizationModelLimits).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useSetOrganizationModelLimits>);
});

describe("MyRateLimitsPage", () => {
  it("shows a member their tier, the spend left to the next tier, and their limits without edit controls", () => {
    mockUsage(usage({}));

    render(<MyRateLimitsPage />);

    expect(screen.getByText("Tier 1")).toBeInTheDocument();
    expect(screen.getByText("$60.00 more moves you to Tier 2.")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Progress to Tier 2" })).toHaveAttribute("aria-valuenow", "40");
    expect(screen.getByText("claude-opus")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit limits/ })).not.toBeInTheDocument();
  });

  it("lets an organization admin edit a model's limits", () => {
    mockUsage(usage({ can_edit_limits: true, next_tier: null }));

    render(<MyRateLimitsPage />);

    expect(screen.getByRole("button", { name: "Edit limits for claude-opus" })).toBeInTheDocument();
    expect(screen.queryByRole("meter", { name: /Progress to/ })).not.toBeInTheDocument();
  });

  it("tells a user outside any organization that no tier limits apply", () => {
    vi.mocked(useMyRateLimitOrganizations).mockReturnValue({ isPending: false, data: [] } as unknown as ReturnType<
      typeof useMyRateLimitOrganizations
    >);

    render(<MyRateLimitsPage />);

    expect(screen.getByText(/not part of an organization/)).toBeInTheDocument();
  });
});
