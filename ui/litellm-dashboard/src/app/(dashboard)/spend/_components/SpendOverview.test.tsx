import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useHomeUsage } from "@/app/(dashboard)/home/_components/useHomeUsage";
import {
  useMyRateLimitOrganizations,
  useOrganizationTierUsage,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import { useCurrentUser } from "@/app/(dashboard)/hooks/users/useCurrentUser";

import { SpendOverview } from "./SpendOverview";

vi.mock("@/app/(dashboard)/hooks/users/useCurrentUser", () => ({ useCurrentUser: vi.fn() }));
vi.mock("@/app/(dashboard)/home/_components/useHomeUsage", () => ({ HOME_USAGE_DAYS: 7, useHomeUsage: vi.fn() }));
vi.mock("@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers", () => ({
  useMyRateLimitOrganizations: vi.fn(),
  useOrganizationTierUsage: vi.fn(),
}));

const ready = <T,>(data: T) => ({ isPending: false, isError: false, data });
const pending = { isPending: true, isError: false, data: undefined };

const TOTALS = {
  spend: 3,
  requests: 1200,
  successful: 1200,
  failed: 0,
  tokens: 2_500_000,
  inputTokens: 2_000_000,
  cacheReadTokens: 500_000,
  outputTokens: 500_000,
  cacheWriteTokens: 0,
  avgCostPerRequest: 0,
  avgLatencyMs: null,
  successRate: 100,
};

const LOADED_USAGE = {
  results: [],
  totals: TOTALS,
  loading: false,
  requestCountsPending: false,
  failed: false,
  budget: null,
  retry: () => undefined,
};

const mockUsage = (overrides: Partial<ReturnType<typeof useHomeUsage>> = {}) =>
  vi.mocked(useHomeUsage).mockReturnValue({ ...LOADED_USAGE, ...overrides });

const mockUser = (user: Readonly<{ spend: number; max_budget: number | null; budget_reset_at: string | null }>) =>
  vi.mocked(useCurrentUser).mockReturnValue(ready(user) as unknown as ReturnType<typeof useCurrentUser>);

const mockRateLimits = (organizations: readonly unknown[], usage: unknown) => {
  vi.mocked(useMyRateLimitOrganizations).mockReturnValue(
    ready(organizations) as unknown as ReturnType<typeof useMyRateLimitOrganizations>,
  );
  vi.mocked(useOrganizationTierUsage).mockReturnValue(usage as ReturnType<typeof useOrganizationTierUsage>);
};

const card = (name: string) => screen.getByRole("link", { name });

describe("SpendOverview", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUser({ spend: 42, max_budget: 100, budget_reset_at: "2026-12-01T12:00:00Z" });
    mockUsage();
    mockRateLimits(
      [{ organization_id: "org-1", organization_alias: "Research", can_edit_limits: false }],
      ready({
        tier: { tier_id: "tier-2", tier_alias: "Scale" },
        models: [
          {
            model: "gpt-small",
            uses_default_limits: false,
            metrics: [{ metric: "rpm", limit: 100, peak_used: 90, peak_utilization_bps: 9000, tier_limit: 100 }],
          },
        ],
      }),
    );
  });

  it("links every card to its detail page and shows its headline", () => {
    render(<SpendOverview />);

    expect(card("Cost this period")).toHaveAttribute("href", "/ui/spend-limits");
    expect(card("Cost this period")).toHaveAccessibleDescription("$42.00 of $100.00 limit, resets Dec 1, 2026");
    expect(screen.getByRole("meter", { name: "Budget used" })).toHaveAttribute("aria-valuenow", "42");

    expect(card("Usage, last 7 days")).toHaveAttribute("href", "/ui/usage");
    expect(card("Usage, last 7 days")).toHaveAccessibleDescription("1.2K requests 2.5M tokens");

    expect(card("Rate limits")).toHaveAttribute("href", "/ui/rate-limits");
    expect(card("Rate limits")).toHaveAccessibleDescription("Scale Peak 90% of RPM on gpt-small");

    expect(card("Cache analysis")).toHaveAttribute("href", "/ui/cache-analysis");
    expect(card("Cache analysis")).toHaveAccessibleDescription("25% 500K of 2M input tokens from cache");
  });

  it("asks for the first organization's tier usage", () => {
    render(<SpendOverview />);

    expect(useOrganizationTierUsage).toHaveBeenCalledWith("org-1");
  });

  it("shows no limit and no tier for a user without a budget or an organization", () => {
    mockUser({ spend: 5, max_budget: null, budget_reset_at: null });
    mockRateLimits([], pending);

    render(<SpendOverview />);

    expect(card("Cost this period")).toHaveAccessibleDescription("$5.00 No limit set");
    expect(screen.queryByRole("meter", { name: "Budget used" })).not.toBeInTheDocument();
    expect(card("Rate limits")).toHaveAccessibleDescription("No tier No tier limits apply to you");
  });

  it("marks usage-based cards unavailable when the activity query fails", () => {
    mockUsage({ failed: true });

    render(<SpendOverview />);

    expect(card("Usage, last 7 days")).toHaveAccessibleDescription("Unavailable Could not load this summary");
    expect(card("Cache analysis")).toHaveAccessibleDescription("Unavailable Could not load this summary");
    expect(card("Cost this period")).toHaveAccessibleDescription("$42.00 of $100.00 limit, resets Dec 1, 2026");
  });
});
