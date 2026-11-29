import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { NuqsTestingAdapter, type OnUrlUpdateFunction } from "nuqs/adapters/testing";
import { vi, test, expect, afterEach, beforeEach, describe, type Mock } from "vitest";
import { renderWithProviders, testQueryClient } from "../../../tests/test-utils";
import OrganizationInfoView from "./organization_view";
import { useOrganization } from "@/app/(dashboard)/hooks/organizations/useOrganizations";
import { registerAuthTokenGetter, registerBaseUrlGetter } from "@/lib/http/runtime";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/organizations",
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

// Mock networking calls used by the component's mutation handlers.
vi.mock("../networking", () => {
  return {
    __esModule: true,
    organizationMemberAddCall: vi.fn(),
    organizationMemberUpdateCall: vi.fn(),
    organizationMemberDeleteCall: vi.fn(),
    serverRootPath: "",
    getProxyBaseUrl: () => "http://localhost:4000",
    getUiPageUrl: (url: string) => url,
  };
});

// Mock the React Query hook the component now reads org data from. The component
// also imports organizationKeys (used inside mutation handlers for invalidation),
// so provide a stub shape here too.
vi.mock("@/app/(dashboard)/hooks/organizations/useOrganizations", () => ({
  useOrganization: vi.fn(),
  organizationKeys: {
    all: ["organizations"],
    list: () => ["organizations", "list", { params: {} }],
    detail: (id: string) => ["organizations", "detail", id],
  },
}));

const mockUseOrganization = vi.mocked(useOrganization);

const mockSetDiscount = vi.fn();
vi.mock("@/app/(dashboard)/hooks/organizations/useOrganizationDiscount", () => ({
  useSetOrganizationDiscount: () => ({ mutate: mockSetDiscount, isPending: false }),
}));

// Mock noisy/heavy child components to keep this test focused on render
vi.mock("../object_permissions_view", () => ({
  __esModule: true,
  default: () => <div data-testid="object-permissions-view" />,
}));
vi.mock("../team/edit_membership", () => ({
  __esModule: true,
  default: () => null,
}));
vi.mock("../common_components/user_search_modal", () => ({
  __esModule: true,
  default: ({ isVisible }: { isVisible: boolean }) =>
    isVisible ? <div role="dialog" aria-label="Add by user" /> : null,
}));
vi.mock("../vector_store_management/VectorStoreSelector", () => ({
  __esModule: true,
  default: () => null,
}));
vi.mock("../mcp_server_management/MCPServerSelector", () => ({
  __esModule: true,
  default: () => null,
}));
const mockUseTeamsData = {
  data: [
    {
      team_id: "team_123",
      team_alias: "Engineering Team",
    },
    {
      team_id: "team_456",
      team_alias: "Marketing Team",
    },
  ],
};

const mockUseTeams = vi.fn(() => mockUseTeamsData);

vi.mock("@/app/(dashboard)/hooks/teams/useTeams", () => ({
  useTeams: () => mockUseTeams(),
  useTeam: () => ({ data: undefined }),
}));

const mockOrg = {
  organization_alias: "Acme Corp",
  organization_id: "org_123",
  created_at: new Date().toISOString(),
  updated_at: new Date().toISOString(),
  created_by: "admin@example.com",
  spend: 0,
  models: ["gpt-4o-mini"],
  litellm_budget_table: {
    tpm_limit: null,
    rpm_limit: null,
    max_budget: 1000,
    budget_duration: "30d",
    max_parallel_requests: null,
  },
  object_permission: {},
  members: [],
  teams: [],
  metadata: null,
};

beforeEach(() => {
  mockUseOrganization.mockReset();
});

test("renders organization view after loading data", async () => {
  mockUseOrganization.mockReturnValue({ data: mockOrg, isLoading: false } as any);

  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={false}
      is_proxy_admin={false}
      userModels={[]}
    />,
  );

  const [orgName] = await screen.findAllByText("Acme Corp");
  expect(orgName).toBeInTheDocument();
});

test("should display empty state when organization has no members", async () => {
  mockUseOrganization.mockReturnValue({ data: mockOrg, isLoading: false } as any);

  const user = userEvent.setup();
  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={false}
      is_proxy_admin={false}
      userModels={[]}
    />,
  );

  await waitFor(() => {
    expect(screen.getByText("Acme Corp")).toBeInTheDocument();
  });

  await user.click(screen.getByRole("tab", { name: "Members" }));

  await waitFor(() => {
    expect(screen.getByText("No members found")).toBeInTheDocument();
  });
});

test("keeps the members pager on its page when an admin opens a member's edit dialog", async () => {
  const members = Array.from({ length: 30 }, (_, index) => ({
    user_id: `user${index + 1}`,
    user_email: `user${index + 1}@example.com`,
    user_role: "internal_user",
    spend: 0,
    user: { user_alias: `alias${String(index + 1).padStart(2, "0")}` },
  }));
  mockUseOrganization.mockReturnValue({ data: { ...mockOrg, members }, isLoading: false } as unknown as ReturnType<
    typeof useOrganization
  >);

  const user = userEvent.setup();
  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={true}
      is_proxy_admin={false}
      userModels={[]}
    />,
  );

  await user.click(screen.getByRole("tab", { name: "Members" }));
  await user.click(screen.getByTestId("pagination-next"));
  expect(screen.getByText("Showing 26-30 of 30")).toBeInTheDocument();

  await user.click(within(screen.getByRole("row", { name: /alias27/ })).getByTestId("edit-member"));

  expect(screen.getByText("Showing 26-30 of 30")).toBeInTheDocument();
});

describe("adding a member", () => {
  afterEach(() => vi.restoreAllMocks());

  const renderMembersTab = async (isProxyAdmin: boolean) => {
    mockUseOrganization.mockReturnValue({ data: mockOrg, isLoading: false } as unknown as ReturnType<
      typeof useOrganization
    >);
    const user = userEvent.setup();
    renderWithProviders(
      <OrganizationInfoView
        organizationId="org_123"
        onClose={() => {}}
        accessToken="test-token"
        is_org_admin={!isProxyAdmin}
        is_proxy_admin={isProxyAdmin}
        userModels={[]}
      />,
    );
    await user.click(screen.getByRole("tab", { name: "Members" }));
    await user.click(screen.getByRole("button", { name: "Add Member" }));
    return user;
  };

  test("an org admin invites a teammate into this organization by email and gets the link", async () => {
    registerBaseUrlGetter(() => "");
    registerAuthTokenGetter(() => null);
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async () =>
        Response.json({ user_id: "u-9", invitation_id: "inv-9", expires_at: "2030-01-08T00:00:00Z" }, { status: 201 }),
      );
    const user = await renderMembersTab(false);

    expect(screen.queryByRole("dialog", { name: "Add by user" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "teammate@example.com" } });
    await user.click(screen.getByRole("button", { name: "Send invite" }));

    expect(await screen.findByRole("textbox", { name: "Invitation link" })).toHaveValue(
      "http://localhost:4000/ui/onboarding?invitation_id=inv-9",
    );
    const invites = fetchSpy.mock.calls
      .map(([request]) => request as Request)
      .filter((request) => new URL(request.url).pathname === "/organization/member_invite");
    expect(invites).toHaveLength(1);
    expect(await invites[0].json()).toStrictEqual({
      organization_id: "org_123",
      email: "teammate@example.com",
      role: "member",
    });
  });

  test("a proxy admin still adds existing users instead of inviting", async () => {
    await renderMembersTab(true);

    expect(screen.getByRole("dialog", { name: "Add by user" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Invite a teammate" })).not.toBeInTheDocument();
  });
});

test("should display team aliases when teams are available", async () => {
  const orgWithTeams = {
    ...mockOrg,
    teams: [{ team_id: "team_123" }, { team_id: "team_456" }],
  };
  mockUseOrganization.mockReturnValue({ data: orgWithTeams, isLoading: false } as any);

  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={false}
      is_proxy_admin={false}
      userModels={[]}
    />,
  );

  await waitFor(() => {
    expect(screen.getByText("Engineering Team")).toBeInTheDocument();
    expect(screen.getByText("Marketing Team")).toBeInTheDocument();
  });
});

test("should display team ID as fallback when alias is not found", async () => {
  mockUseTeams.mockReturnValueOnce({
    data: [
      {
        team_id: "team_123",
        team_alias: "Engineering Team",
      },
    ],
  });

  const orgWithUnknownTeam = {
    ...mockOrg,
    teams: [{ team_id: "team_999" }],
  };
  mockUseOrganization.mockReturnValue({ data: orgWithUnknownTeam, isLoading: false } as any);

  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={false}
      is_proxy_admin={false}
      userModels={[]}
    />,
  );

  await waitFor(() => {
    expect(screen.getByText("team_999")).toBeInTheDocument();
  });
});

test("links each team badge to that team's detail page", async () => {
  const orgWithTeams = {
    ...mockOrg,
    teams: [{ team_id: "team_123" }, { team_id: "team_456" }],
  };
  mockUseOrganization.mockReturnValue({ data: orgWithTeams, isLoading: false } as any);

  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={false}
      is_proxy_admin={false}
      userModels={[]}
    />,
  );

  await waitFor(() => {
    expect(screen.getByRole("link", { name: "Engineering Team" })).toHaveAttribute(
      "href",
      expect.stringContaining("/teams?team=team_123"),
    );
    expect(screen.getByRole("link", { name: "Marketing Team" })).toHaveAttribute(
      "href",
      expect.stringContaining("/teams?team=team_456"),
    );
  });
});

test("model badges stay non-clickable", async () => {
  mockUseOrganization.mockReturnValue({ data: mockOrg, isLoading: false } as any);

  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={false}
      is_proxy_admin={false}
      userModels={[]}
    />,
  );

  await waitFor(() => {
    expect(screen.getByText("gpt-4o-mini")).toBeInTheDocument();
  });
  expect(screen.queryByRole("link", { name: "gpt-4o-mini" })).not.toBeInTheDocument();
});

test("should keep unsaved settings edits when switching tabs and back", async () => {
  mockUseOrganization.mockReturnValue({ data: mockOrg, isLoading: false } as any);

  const user = userEvent.setup();
  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={false}
      is_proxy_admin={true}
      userModels={[]}
    />,
  );

  await user.click(screen.getByRole("tab", { name: "Settings" }));
  await user.click(await screen.findByRole("button", { name: /Edit Settings/i }));

  const alias = await screen.findByLabelText(/Organization Name/i);
  await user.clear(alias);
  fireEvent.change(alias, { target: { value: "Renamed Org" } });
  expect(alias).toHaveValue("Renamed Org");

  await user.click(screen.getByRole("tab", { name: "Overview" }));
  await user.click(screen.getByRole("tab", { name: "Settings" }));

  expect(screen.getByLabelText(/Organization Name/i)).toHaveValue("Renamed Org");
});

test("renders a tpm/rpm limit of 0 as 0 in the overview and settings tabs, never as Unlimited", async () => {
  const zeroLimitOrg = {
    ...mockOrg,
    litellm_budget_table: { ...mockOrg.litellm_budget_table, tpm_limit: 0, rpm_limit: 0 },
  };
  mockUseOrganization.mockReturnValue({ data: zeroLimitOrg, isLoading: false } as unknown as ReturnType<
    typeof useOrganization
  >);

  const user = userEvent.setup();
  renderWithProviders(
    <OrganizationInfoView
      organizationId="org_123"
      onClose={() => {}}
      accessToken="test-token"
      is_org_admin={false}
      is_proxy_admin={true}
      userModels={[]}
    />,
  );

  const overview = await screen.findByRole("tabpanel", { name: "Overview" });
  expect(within(overview).getByText("TPM: 0")).toBeInTheDocument();
  expect(within(overview).getByText("RPM: 0")).toBeInTheDocument();

  await user.click(screen.getByRole("tab", { name: "Settings" }));
  const settings = await screen.findByRole("tabpanel", { name: "Settings" });
  expect(within(settings).getByText("TPM: 0")).toBeInTheDocument();
  expect(within(settings).getByText("RPM: 0")).toBeInTheDocument();
  expect(screen.queryByText("TPM: Unlimited")).not.toBeInTheDocument();
  expect(screen.queryByText("RPM: Unlimited")).not.toBeInTheDocument();
});

const renderOrgView = (props: { is_proxy_admin?: boolean } = {}) => (
  <OrganizationInfoView
    organizationId="org_123"
    onClose={() => {}}
    accessToken="test-token"
    is_org_admin={false}
    is_proxy_admin={props.is_proxy_admin ?? false}
    userModels={[]}
  />
);

const lastSearchParams = (onUrlUpdate: Mock<OnUrlUpdateFunction>) => onUrlUpdate.mock.calls.at(-1)?.[0].searchParams;

describe("organization detail tab in the URL (?org_tab=)", () => {
  beforeEach(() => {
    mockUseOrganization.mockReturnValue({ data: mockOrg, isLoading: false } as unknown as ReturnType<
      typeof useOrganization
    >);
  });

  test("opens on the tab named by ?org_tab=", () => {
    renderWithProviders(renderOrgView(), { searchParams: "?org=org_123&org_tab=members" });

    expect(screen.getByRole("tab", { name: "Members" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("No members found")).toBeInTheDocument();
  });

  test("the settings deep link used by the list's Edit action opens the Settings tab", () => {
    renderWithProviders(renderOrgView({ is_proxy_admin: true }), { searchParams: "?org=org_123&org_tab=settings" });

    expect(screen.getByRole("tab", { name: "Settings" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("button", { name: /Edit Settings/i })).toBeInTheDocument();
  });

  test("opens on Overview when the URL names no tab", () => {
    renderWithProviders(renderOrgView(), { searchParams: "?org=org_123" });

    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");
  });

  test("writes the selected tab to ?org_tab= and drops it again for Overview", async () => {
    const user = userEvent.setup();
    const onUrlUpdate = vi.fn<OnUrlUpdateFunction>();
    renderWithProviders(renderOrgView(), { searchParams: "?org=org_123", onUrlUpdate });

    await user.click(screen.getByRole("tab", { name: "Settings" }));

    await waitFor(() => expect(lastSearchParams(onUrlUpdate)?.get("org_tab")).toBe("settings"));
    expect(lastSearchParams(onUrlUpdate)?.get("org")).toBe("org_123");
    expect(screen.getByRole("tab", { name: "Settings" })).toHaveAttribute("aria-selected", "true");

    await user.click(screen.getByRole("tab", { name: "Overview" }));

    await waitFor(() => expect(lastSearchParams(onUrlUpdate)?.has("org_tab")).toBe(false));
    expect(lastSearchParams(onUrlUpdate)?.get("org")).toBe("org_123");
  });

  test("falls back to Overview for an unknown ?org_tab= and removes it from the URL", async () => {
    const onUrlUpdate = vi.fn<OnUrlUpdateFunction>();
    render(renderOrgView(), {
      wrapper: ({ children }) => (
        <NuqsTestingAdapter
          searchParams="?org=org_123&org_tab=billing"
          onUrlUpdate={onUrlUpdate}
          hasMemory
          resetUrlUpdateQueueOnMount={false}
        >
          <QueryClientProvider client={testQueryClient}>{children}</QueryClientProvider>
        </NuqsTestingAdapter>
      ),
    });

    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    expect(lastSearchParams(onUrlUpdate)?.has("org_tab")).toBe(false);
    expect(lastSearchParams(onUrlUpdate)?.get("org")).toBe("org_123");
  });

  test("follows back and forward navigation between tabs while the detail view stays open", () => {
    const atUrl = (searchParams: string) => (
      <NuqsTestingAdapter searchParams={searchParams} hasMemory>
        <QueryClientProvider client={testQueryClient}>{renderOrgView()}</QueryClientProvider>
      </NuqsTestingAdapter>
    );
    const { rerender } = render(atUrl("?org=org_123&org_tab=members"));
    expect(screen.getByRole("tab", { name: "Members" })).toHaveAttribute("aria-selected", "true");

    rerender(atUrl("?org=org_123"));
    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");

    rerender(atUrl("?org=org_123&org_tab=members"));
    expect(screen.getByRole("tab", { name: "Members" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("No members found")).toBeInTheDocument();
  });
});

describe("what an org admin who is not a proxy admin sees", () => {
  const renderAs = (isProxyAdmin: boolean, members: object[] = []) => {
    mockUseOrganization.mockReturnValue({ data: { ...mockOrg, members }, isLoading: false } as unknown as ReturnType<
      typeof useOrganization
    >);
    return renderWithProviders(
      <OrganizationInfoView
        organizationId="org_123"
        onClose={() => {}}
        accessToken="test-token"
        is_org_admin={!isProxyAdmin}
        is_proxy_admin={isProxyAdmin}
        userModels={[]}
      />,
      { searchParams: "?org=org_123&org_tab=settings" },
    );
  };

  test.each([
    [false, false],
    [true, true],
  ])("the settings tab offers Edit Settings only to a proxy admin (proxy admin=%s)", (isProxyAdmin, offered) => {
    renderAs(isProxyAdmin);

    expect(screen.getByText("Organization Settings")).toBeInTheDocument();
    expect(Boolean(screen.queryByRole("button", { name: /Edit Settings/i }))).toBe(offered);
  });

  test("the members table and its role filter use the customer role names", async () => {
    const user = userEvent.setup();
    renderAs(false, [
      { user_id: "u-viewer", user_email: "viewer@example.com", user_role: "internal_user_viewer", spend: 0 },
      { user_id: "u-admin", user_email: "owner@example.com", user_role: "org_admin", spend: 0 },
    ]);

    await user.click(screen.getByRole("tab", { name: "Members" }));
    expect(within(screen.getByRole("row", { name: /viewer@example.com/ })).getByText("Viewer")).toBeInTheDocument();
    expect(
      within(screen.getByRole("row", { name: /owner@example.com/ })).getByText("Organization admin"),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /filters/i }));
    await user.click(screen.getByTestId("filter-role"));
    expect(await screen.findByRole("option", { name: "Viewer" })).toBeInTheDocument();
    expect(screen.queryByText(/internal_user_viewer/i)).not.toBeInTheDocument();
  });
});

describe("organization discount", () => {
  const renderOverview = (isOrgAdmin: boolean, isProxyAdmin: boolean) => {
    mockUseOrganization.mockReturnValue({
      data: { ...mockOrg, discount_multiplier: 0.9 },
      isLoading: false,
    } as unknown as ReturnType<typeof useOrganization>);
    renderWithProviders(
      <OrganizationInfoView
        organizationId="org_123"
        onClose={() => {}}
        accessToken="test-token"
        is_org_admin={isOrgAdmin}
        is_proxy_admin={isProxyAdmin}
        userModels={[]}
      />,
    );
  };

  beforeEach(() => mockSetDiscount.mockReset());

  test("shows an organization admin the discount without a way to change it", () => {
    renderOverview(true, false);

    expect(screen.getByText("Discount ×0.90 (10% off)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit discount" })).not.toBeInTheDocument();
  });

  test("lets a proxy admin set a new discount", async () => {
    const user = userEvent.setup();
    renderOverview(false, true);

    await user.click(screen.getByRole("button", { name: "Edit discount" }));
    fireEvent.change(screen.getByLabelText("Discount multiplier"), { target: { value: "0.85" } });
    expect(screen.getByText("Discount ×0.85 (15% off)")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save discount" }));

    expect(mockSetDiscount).toHaveBeenCalledWith(
      { organizationId: "org_123", discountMultiplier: 0.85 },
      expect.anything(),
    );
  });

  test("refuses a discount outside the allowed range without calling the server", async () => {
    const user = userEvent.setup();
    renderOverview(false, true);

    await user.click(screen.getByRole("button", { name: "Edit discount" }));
    fireEvent.change(screen.getByLabelText("Discount multiplier"), { target: { value: "0" } });
    await user.click(screen.getByRole("button", { name: "Save discount" }));

    expect(screen.getByRole("alert")).toHaveTextContent("greater than 0 and at most 10");
    expect(mockSetDiscount).not.toHaveBeenCalled();
  });
});
