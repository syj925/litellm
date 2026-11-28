import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useKeys } from "@/app/(dashboard)/hooks/keys/useKeys";
import { useOrganizations } from "@/app/(dashboard)/hooks/organizations/useOrganizations";
import { useAllTeams } from "@/app/(dashboard)/hooks/teams/useTeams";
import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import { useCurrentUser } from "@/app/(dashboard)/hooks/users/useCurrentUser";

import { SpendLimitsPage } from "./SpendLimitsPage";

vi.mock("@/app/(dashboard)/hooks/useAuthorized", () => ({ default: vi.fn() }));
vi.mock("@/app/(dashboard)/hooks/users/useCurrentUser", () => ({ useCurrentUser: vi.fn() }));
vi.mock("@/app/(dashboard)/hooks/organizations/useOrganizations", () => ({ useOrganizations: vi.fn() }));
vi.mock("@/app/(dashboard)/hooks/teams/useTeams", () => ({ useAllTeams: vi.fn() }));
vi.mock("@/app/(dashboard)/hooks/keys/useKeys", () => ({ useKeys: vi.fn() }));

const ready = <T,>(data: T) => ({ isPending: false, isError: false, data });

type MockData = Readonly<{
  organizations?: readonly unknown[];
  teams?: readonly unknown[];
  keys?: readonly unknown[];
  totalKeys?: number;
}>;

const ME = {
  user_id: "me",
  user_alias: null,
  user_email: "me@example.com",
  spend: 85,
  max_budget: 100,
  budget_duration: "30d",
  budget_reset_at: "2026-12-01T12:00:00Z",
};

const mockQueries = ({ organizations = [], teams = [], keys = [], totalKeys = keys.length }: MockData) => {
  const keyPage = { keys, total_count: totalKeys, current_page: 1, total_pages: 1 };
  vi.mocked(useOrganizations).mockReturnValue(ready(organizations) as unknown as ReturnType<typeof useOrganizations>);
  vi.mocked(useAllTeams).mockReturnValue(ready(teams) as unknown as ReturnType<typeof useAllTeams>);
  vi.mocked(useKeys).mockReturnValue(ready(keyPage) as unknown as ReturnType<typeof useKeys>);
};

beforeEach(() => {
  vi.mocked(useAuthorized).mockReturnValue({ userId: "me" } as unknown as ReturnType<typeof useAuthorized>);
  vi.mocked(useCurrentUser).mockReturnValue(ready(ME) as unknown as ReturnType<typeof useCurrentUser>);
});

describe("SpendLimitsPage", () => {
  it("shows a user with no organization, team or key their own budget", () => {
    mockQueries({});

    render(<SpendLimitsPage />);

    const own = within(screen.getByRole("list", { name: "Your personal budget" }));
    expect(own.getByText("me@example.com")).toBeInTheDocument();
    expect(own.getByText("$85.00")).toBeInTheDocument();
    expect(own.getByText("/ $100.00")).toBeInTheDocument();
    expect(own.getByRole("meter", { name: "me@example.com budget used" })).toHaveAttribute("aria-valuenow", "85");
    expect(own.getByText("Resets monthly · Next reset Dec 1, 2026")).toBeInTheDocument();
    expect(screen.getByText("You are not part of an organization.")).toBeInTheDocument();
    expect(screen.getByText("You are not on any team.")).toBeInTheDocument();
    expect(screen.getByText("You have no API keys.")).toBeInTheDocument();
  });

  it("shows organization budgets without ever rendering the member list", () => {
    mockQueries({
      organizations: [
        {
          organization_id: "org-1",
          organization_alias: "Research",
          spend: 10,
          litellm_budget_table: { max_budget: null },
          members: [{ user_id: "colleague-id", user_email: "colleague@example.com", user_role: "org_admin" }],
          users: [{ user_id: "colleague-id", user_email: "colleague@example.com" }],
        },
      ],
    });

    render(<SpendLimitsPage />);

    const orgs = within(screen.getByRole("list", { name: "Organization budgets" }));
    expect(orgs.getByText("Research")).toBeInTheDocument();
    expect(orgs.getByText("/ No limit")).toBeInTheDocument();
    expect(orgs.queryByRole("meter")).not.toBeInTheDocument();
    expect(screen.queryByText(/colleague/)).not.toBeInTheDocument();
    expect(screen.queryByText(/org_admin/)).not.toBeInTheDocument();
  });

  it("lists team and key budgets tightest first and leaves out other people's keys", () => {
    mockQueries({
      teams: [
        { team_id: "t1", team_alias: "Roomy", spend: 1, max_budget: 100, budget_duration: null },
        { team_id: "t2", team_alias: "Nearly out", spend: 99, max_budget: 100, budget_duration: "7d" },
      ],
      keys: [
        { token: "k1", key_alias: "mine", key_name: "sk-...1", user_id: "me", spend: 2, max_budget: null },
        { token: "k2", key_alias: "theirs", key_name: "sk-...2", user_id: "teammate", spend: 2, max_budget: null },
      ],
    });

    render(<SpendLimitsPage />);

    const [first, second] = within(screen.getByRole("list", { name: "Team budgets" })).getAllByRole("listitem");
    expect(first).toHaveTextContent("Nearly out");
    expect(second).toHaveTextContent("Roomy");
    expect(screen.getByRole("meter", { name: "Nearly out budget used" })).toHaveAttribute("aria-valuetext", "99% used");
    const keyList = within(screen.getByRole("list", { name: "API key budgets" }));
    expect(keyList.getByText("mine")).toBeInTheDocument();
    expect(screen.queryByText("theirs")).not.toBeInTheDocument();
  });

  it("asks the key list for the user's own keys only, so teammates' keys cannot crowd them out", () => {
    mockQueries({});

    render(<SpendLimitsPage />);

    expect(vi.mocked(useKeys)).toHaveBeenCalledWith(
      1,
      expect.any(Number),
      expect.objectContaining({ ownKeysOnly: true }),
      expect.anything(),
    );
  });

  it("says when only the first page of keys is shown", () => {
    mockQueries({
      keys: [{ token: "k1", key_alias: "mine", key_name: "sk-...1", user_id: "me", spend: 0, max_budget: 1 }],
      totalKeys: 250,
    });

    render(<SpendLimitsPage />);

    expect(screen.getByText("Showing budgets for the first 100 keys only.")).toBeInTheDocument();
  });

  it("reports an organization response it cannot read instead of showing no organization", () => {
    mockQueries({ organizations: [{ organization_alias: "missing id" }] });

    render(<SpendLimitsPage />);

    expect(screen.getByText("Could not load organization budgets.")).toBeInTheDocument();
    expect(screen.queryByText("You are not part of an organization.")).not.toBeInTheDocument();
  });
});
