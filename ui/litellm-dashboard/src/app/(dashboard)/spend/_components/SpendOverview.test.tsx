import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useDailyActivityRange } from "@/app/(dashboard)/components/costs/useDailyActivityRange";
import {
  useMyRateLimitOrganizations,
  useOrganizationTierUsage,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import { useOrganizations } from "@/app/(dashboard)/hooks/organizations/useOrganizations";
import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import { useCurrentUser } from "@/app/(dashboard)/hooks/users/useCurrentUser";

import { SpendOverview } from "./SpendOverview";

vi.mock("@/app/(dashboard)/hooks/users/useCurrentUser", () => ({ useCurrentUser: vi.fn() }));
vi.mock("@/app/(dashboard)/components/costs/useDailyActivityRange", () => ({ useDailyActivityRange: vi.fn() }));
vi.mock("@/app/(dashboard)/hooks/useAuthorized", () => ({ default: vi.fn() }));
vi.mock("@/app/(dashboard)/hooks/organizations/useOrganizations", () => ({ useOrganizations: vi.fn() }));
vi.mock("@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers", () => ({
  useMyRateLimitOrganizations: vi.fn(),
  useOrganizationTierUsage: vi.fn(),
}));

const ready = <T,>(data: T) => ({ isPending: false, isError: false, data });
const pending = { isPending: true, isError: false, data: undefined };

const LOADED_ACTIVITY = {
  dateValue: {},
  onDateChange: () => undefined,
  results: [],
  metadata: {
    total_api_requests: 1200,
    total_successful_requests: 1200,
    total_tokens: 2_500_000,
    total_prompt_tokens: 2_000_000,
    total_cache_read_input_tokens: 500_000,
  },
  loading: false,
  failed: false,
  scope: {},
};

const mockUsage = (overrides: Partial<typeof LOADED_ACTIVITY> = {}) =>
  vi
    .mocked(useDailyActivityRange)
    .mockReturnValue({ ...LOADED_ACTIVITY, ...overrides } as unknown as ReturnType<typeof useDailyActivityRange>);

const mockUser = (user: Readonly<{ spend: number; max_budget: number | null; budget_reset_at: string | null }>) =>
  vi.mocked(useCurrentUser).mockReturnValue(ready(user) as unknown as ReturnType<typeof useCurrentUser>);

const mockRateLimits = (organizations: readonly unknown[], usage: unknown) => {
  vi.mocked(useMyRateLimitOrganizations).mockReturnValue(
    ready(organizations) as unknown as ReturnType<typeof useMyRateLimitOrganizations>,
  );
  vi.mocked(useOrganizationTierUsage).mockReturnValue(usage as ReturnType<typeof useOrganizationTierUsage>);
};

const mockSession = (userRole: string, organizations: readonly unknown[] = []) => {
  vi.mocked(useAuthorized).mockReturnValue({
    accessToken: "token",
    userId: "user-1",
    userRole,
  } as unknown as ReturnType<typeof useAuthorized>);
  vi.mocked(useOrganizations).mockReturnValue(ready(organizations) as unknown as ReturnType<typeof useOrganizations>);
};

const BUDGETED_ORGANIZATION = { organization_id: "org-1", spend: 0.25, litellm_budget_table: { max_budget: 0.5 } };

const card = (name: string) => screen.getByRole("link", { name });

describe("SpendOverview", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockSession("Internal User");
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

  it("shows a customer without a budget of their own the organization budget, as Home and Usage do", () => {
    mockSession("Internal User", [BUDGETED_ORGANIZATION]);
    mockUser({ spend: 0.1, max_budget: null, budget_reset_at: null });

    render(<SpendOverview />);

    expect(card("Cost this period")).toHaveAccessibleDescription("$0.10 $0.25 of $0.50 organization budget");
    expect(screen.getByRole("meter", { name: "Budget used" })).toHaveAttribute("aria-valuenow", "50");
  });

  it("keeps a proxy admin on their own budget even when they belong to one budgeted organization", () => {
    mockSession("proxy_admin", [BUDGETED_ORGANIZATION]);
    mockUser({ spend: 0.1, max_budget: null, budget_reset_at: null });

    render(<SpendOverview />);

    expect(card("Cost this period")).toHaveAccessibleDescription("$0.10 No limit set");
  });

  it("marks usage-based cards unavailable when the activity query fails", () => {
    mockUsage({ failed: true });

    render(<SpendOverview />);

    expect(card("Usage, last 7 days")).toHaveAccessibleDescription("Unavailable Could not load this summary");
    expect(card("Cache analysis")).toHaveAccessibleDescription("Unavailable Could not load this summary");
    expect(card("Cost this period")).toHaveAccessibleDescription("$42.00 of $100.00 limit, resets Dec 1, 2026");
  });
});
