/* @vitest-environment jsdom */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/http/client";
import { renderWithProviders } from "../../../../../tests/test-utils";
import ViewUserDashboard from "./view_users";

const userListCall = vi.fn();

// Mock the networking module
vi.mock("@/components/networking", () => ({
  userListCall: (...args: unknown[]) => userListCall(...args),
  userDeleteCall: vi.fn().mockResolvedValue({}),
  getPossibleUserRoles: vi.fn().mockResolvedValue({
    Admin: { ui_label: "Admin" },
    User: { ui_label: "User" },
  }),
  modelAvailableCall: vi.fn().mockResolvedValue({ data: [] }),
  invitationCreateCall: vi.fn().mockResolvedValue({}),
  userUpdateUserCall: vi.fn().mockResolvedValue({}),
  getProxyBaseUrl: vi.fn().mockReturnValue("http://localhost:4000"),
  getUiPageUrl: (url: string) => url,
  getProxyUISettings: vi.fn().mockResolvedValue({
    PROXY_BASE_URL: null,
    PROXY_LOGOUT_URL: null,
    DEFAULT_TEAM_DISABLED: false,
    SSO_ENABLED: false,
  }),
}));

const mockUseOrganizations = vi.fn();
vi.mock("@/app/(dashboard)/hooks/organizations/useOrganizations", () => ({
  useOrganizations: () => mockUseOrganizations(),
}));

// The detail view has its own test; stub it so this file covers the parent's swap.
vi.mock("./view_users/user_info_view", () => ({
  default: function UserInfoViewMock({ userId, startInEditMode }: { userId: string; startInEditMode?: boolean }) {
    return <div data-testid="user-info-view">{`detail:${userId}:${String(Boolean(startInEditMode))}`}</div>;
  },
}));

vi.mock("./default-user-settings/DefaultUserSettingsForm", () => ({
  DefaultUserSettingsForm: function DefaultUserSettingsFormMock() {
    const [value, setValue] = React.useState("");
    return (
      <section aria-label="Default user settings panel">
        <label>
          Default setting
          <input value={value} onChange={(event) => setValue(event.target.value)} />
        </label>
      </section>
    );
  },
}));

const makeUser = (userId: string, email: string) => ({
  user_id: userId,
  user_email: email,
  user_alias: null,
  user_role: "Admin",
  spend: 100.5,
  max_budget: null,
  models: [],
  key_count: 2,
  created_at: "2024-01-01T00:00:00Z",
  updated_at: "2024-01-01T00:00:00Z",
  sso_user_id: null,
  budget_duration: null,
});

const createQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: 0,
      },
    },
  });

const defaultProps = {
  accessToken: "test-token",
  token: "test-token",
  userRole: "Admin",
  userID: "admin-user-id",
  teams: [],
};

const renderDashboard = (overrides: Partial<typeof defaultProps> = {}) =>
  renderWithProviders(
    <QueryClientProvider client={createQueryClient()}>
      <ViewUserDashboard {...defaultProps} {...overrides} />
    </QueryClientProvider>,
  );

describe("ViewUserDashboard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUseOrganizations.mockReturnValue({ data: [] });
    userListCall.mockResolvedValue({
      users: [makeUser("user-1", "test@example.com")],
      total: 1,
      page: 1,
      page_size: 25,
      total_pages: 1,
    });
  });

  it("should render the ViewUserDashboard component", async () => {
    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("Users")).toBeInTheDocument();
    });

    expect(screen.getAllByText("Default User Settings").length).toBeGreaterThan(0);
  });

  it("switches between the users table and default settings tabs for proxy admins", async () => {
    const user = userEvent.setup();
    renderDashboard();

    expect(await screen.findByText("test@example.com")).toBeInTheDocument();

    const usersTab = screen.getByRole("tab", { name: "Users" });
    const settingsTab = screen.getByRole("tab", { name: "Default User Settings" });
    expect(usersTab).toHaveAttribute("aria-selected", "true");

    await user.click(settingsTab);

    expect(settingsTab).toHaveAttribute("aria-selected", "true");
    expect(usersTab).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("region", { name: "Default user settings panel" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Default setting" }), { target: { value: "unsaved change" } });

    await user.click(usersTab);

    expect(usersTab).toHaveAttribute("aria-selected", "true");
    expect(settingsTab).toHaveAttribute("aria-selected", "false");

    await user.click(settingsTab);

    expect(screen.getByRole("textbox", { name: "Default setting" })).toHaveValue("unsaved change");
  });

  it("renders invite and bulk invite as toolbar actions alongside the other admin controls", async () => {
    renderDashboard();

    const inviteButton = await screen.findByRole("button", { name: /\+ add user/i });
    const bulkInviteButton = screen.getByRole("button", { name: /\+ bulk invite users/i });
    const toolbar = screen.getByTestId("toggle-user-selection").parentElement;

    expect(inviteButton.parentElement).toBe(toolbar);
    expect(bulkInviteButton.parentElement).toBe(toolbar);
  });

  it("shows the users table without admin controls for non-proxy admins", async () => {
    renderDashboard({ userRole: "Internal User" });

    expect(await screen.findByText("test@example.com")).toBeInTheDocument();
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
    expect(screen.queryByTestId("toggle-user-selection")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /\+ add user/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /\+ bulk invite users/i })).not.toBeInTheDocument();
  });

  it("titles the page Members for a customer, like their other pages", async () => {
    renderDashboard({ userRole: "Internal User" });

    expect(await screen.findByRole("heading", { level: 1, name: "Members" })).toBeInTheDocument();
    expect(screen.getByText("The people in your organization and their roles")).toBeInTheDocument();
  });

  it("keeps the proxy admin page under its Users and Default User Settings tabs without a page heading", async () => {
    renderDashboard();

    expect(await screen.findByText("test@example.com")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument();
  });

  it.each([403, 401])(
    "tells a member who cannot list users that they lack access instead of showing an empty list (%s)",
    async (status) => {
      userListCall.mockRejectedValue(new ApiError("Not allowed to list users", status, null));
      renderDashboard({ userRole: "Internal User" });

      expect(await screen.findByRole("heading", { name: "You don't have access to users" })).toBeInTheDocument();
      expect(screen.queryByText(/No users found/)).not.toBeInTheDocument();
      expect(screen.queryByRole("table")).not.toBeInTheDocument();
    },
  );

  it("does not blame access for a list request that fails for another reason", async () => {
    userListCall.mockRejectedValue(new ApiError("Database unavailable", 500, null));
    renderDashboard({ userRole: "Internal User" });

    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "You don't have access to users" })).not.toBeInTheDocument();
  });

  it("offers Invite teammate to an org admin who is not a proxy admin, and only to them", async () => {
    mockUseOrganizations.mockReturnValue({
      data: [
        {
          organization_id: "org-1",
          organization_alias: "Acme",
          members: [{ user_id: "admin-user-id", user_role: "org_admin" }],
        },
      ],
    });

    const { unmount } = renderDashboard({ userRole: "Internal User" });
    expect(await screen.findByRole("button", { name: "Invite teammate" })).toBeInTheDocument();
    unmount();

    renderDashboard();
    expect(await screen.findByRole("button", { name: /\+ add user/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Invite teammate" })).not.toBeInTheDocument();
  });

  it("shows an org admin plain role names and only the row actions their routes allow", async () => {
    const user = userEvent.setup();
    mockUseOrganizations.mockReturnValue({
      data: [
        {
          organization_id: "org-1",
          organization_alias: "Acme",
          members: [
            { user_id: "admin-user-id", user_role: "org_admin" },
            { user_id: "user-1", user_role: "org_admin" },
            { user_id: "user-2", user_role: "internal_user" },
          ],
        },
      ],
    });
    const userList = {
      users: [
        { ...makeUser("user-1", "coadmin@example.com"), user_role: "User" },
        { ...makeUser("user-2", "member@example.com"), user_role: "User" },
      ],
      total: 2,
      page: 1,
      page_size: 25,
      total_pages: 1,
    };
    userListCall.mockResolvedValue(userList);

    renderDashboard({ userRole: "Internal User" });

    const coAdminRow = await screen.findByRole("row", { name: /coadmin@example.com/ });
    expect(within(coAdminRow).getByText("Organization admin")).toBeInTheDocument();
    const memberRow = screen.getByRole("row", { name: /member@example.com/ });
    expect(within(memberRow).getByText("Member")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Role/ })).toBeInTheDocument();
    expect(screen.queryByText("Global Proxy Role")).not.toBeInTheDocument();

    await user.click(screen.getByTestId("user-actions-user-2"));
    expect(await screen.findByTestId("user-action-copy")).toBeInTheDocument();
    expect(screen.queryByTestId("user-action-edit")).not.toBeInTheDocument();
    expect(screen.queryByTestId("user-action-delete")).not.toBeInTheDocument();
    expect(screen.queryByTestId("user-action-reset-password")).not.toBeInTheDocument();
  });

  it("keeps actions unavailable while the user list is loading", () => {
    userListCall.mockReturnValue(new Promise(() => undefined));

    renderDashboard();

    expect(screen.getByText("Loading users…")).toBeInTheDocument();
    expect(screen.queryByTestId("toggle-user-selection")).not.toBeInTheDocument();
    expect(screen.queryByTestId("bulk-edit-users")).not.toBeInTheDocument();
  });

  it("should show delete modal after choosing delete from the row actions menu", async () => {
    const user = userEvent.setup();
    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("test@example.com")).toBeInTheDocument();
    });

    expect(screen.queryByText("Delete User?")).not.toBeInTheDocument();

    await user.click(screen.getByTestId("user-actions-user-1"));
    await user.click(await screen.findByTestId("user-action-delete"));

    await waitFor(() => {
      expect(screen.getByText("Delete User?")).toBeInTheDocument();
    });
    expect(
      screen.getByText("Are you sure you want to delete this user? This action cannot be undone."),
    ).toBeInTheDocument();
    expect(screen.getAllByText("user-1").length).toBeGreaterThan(0);
  });

  it("should swap to the detail view when the identity cell is clicked", async () => {
    const user = userEvent.setup();
    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("test@example.com")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /user-1/ }));

    expect(await screen.findByTestId("user-info-view")).toHaveTextContent("detail:user-1:false");
    expect(screen.queryByText("test@example.com")).not.toBeInTheDocument();
  });

  it("should open the detail view in edit mode from the row actions menu", async () => {
    const user = userEvent.setup();
    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("test@example.com")).toBeInTheDocument();
    });

    await user.click(screen.getByTestId("user-actions-user-1"));
    await user.click(await screen.findByTestId("user-action-edit"));

    expect(await screen.findByTestId("user-info-view")).toHaveTextContent("detail:user-1:true");
  });

  describe("bulk edit selection", () => {
    beforeEach(() => {
      userListCall.mockResolvedValue({
        users: [makeUser("user-1", "ada@example.com"), makeUser("user-2", "grace@example.com")],
        total: 2,
        page: 1,
        page_size: 25,
        total_pages: 1,
      });
    });

    it("reveals selection checkboxes only while selection mode is on", async () => {
      const user = userEvent.setup();
      renderDashboard();

      await waitFor(() => {
        expect(screen.getByText("ada@example.com")).toBeInTheDocument();
      });

      expect(screen.queryByTestId("datatable-select-all")).not.toBeInTheDocument();

      await user.click(screen.getByTestId("toggle-user-selection"));
      expect(screen.getByTestId("datatable-select-all")).toBeInTheDocument();

      await user.click(screen.getByTestId("toggle-user-selection"));
      expect(screen.queryByTestId("datatable-select-all")).not.toBeInTheDocument();
    });

    it("counts the selected rows in the bulk edit button and enables it once a row is picked", async () => {
      const user = userEvent.setup();
      renderDashboard();

      await waitFor(() => {
        expect(screen.getByText("ada@example.com")).toBeInTheDocument();
      });

      await user.click(screen.getByTestId("toggle-user-selection"));

      const bulkEdit = screen.getByTestId("bulk-edit-users");
      expect(bulkEdit).toHaveTextContent("Bulk Edit (0 selected)");
      expect(bulkEdit).toBeDisabled();

      await user.click(screen.getByTestId("datatable-select-row-user-2"));
      expect(screen.getByTestId("bulk-edit-users")).toHaveTextContent("Bulk Edit (1 selected)");
      expect(screen.getByTestId("bulk-edit-users")).toBeEnabled();

      await user.click(screen.getByTestId("datatable-select-all"));
      expect(screen.getByTestId("bulk-edit-users")).toHaveTextContent("Bulk Edit (2 selected)");
    });

    it("clears the selection when selection mode is cancelled", async () => {
      const user = userEvent.setup();
      renderDashboard();

      await waitFor(() => {
        expect(screen.getByText("ada@example.com")).toBeInTheDocument();
      });

      await user.click(screen.getByTestId("toggle-user-selection"));
      await user.click(screen.getByTestId("datatable-select-row-user-1"));
      expect(screen.getByTestId("bulk-edit-users")).toHaveTextContent("Bulk Edit (1 selected)");

      await user.click(screen.getByTestId("toggle-user-selection"));
      await user.click(screen.getByTestId("toggle-user-selection"));

      expect(screen.getByTestId("bulk-edit-users")).toHaveTextContent("Bulk Edit (0 selected)");
    });
  });

  describe("server-side query wiring", () => {
    it("requests page 1 with the default created_at desc sort", async () => {
      renderDashboard();

      await waitFor(() => {
        expect(userListCall).toHaveBeenCalled();
      });

      const [, userIds, page, pageSize, , , , , sortBy, sortOrder] = userListCall.mock.calls[0];
      expect(userIds).toBeNull();
      expect(page).toBe(1);
      expect(pageSize).toBe(25);
      expect(sortBy).toBe("created_at");
      expect(sortOrder).toBe("desc");
    });

    it.each([
      ["user_alias", "asc"],
      ["max_budget", "desc"],
      ["updated_at", "asc"],
      ["status", "asc"],
      ["key_count", "desc"],
      ["sso_user_id", "asc"],
    ])("sorts %s through the API and resets pagination", async (field, direction) => {
      const user = userEvent.setup();
      renderDashboard();

      await waitFor(() => {
        expect(screen.getByText("test@example.com")).toBeInTheDocument();
      });

      await user.click(screen.getByTestId(`sort-header-${field}`));

      await waitFor(() => {
        const latest = userListCall.mock.calls[userListCall.mock.calls.length - 1];
        expect(latest[8]).toBe(field);
        expect(latest[9]).toBe(direction);
        expect(latest[2]).toBe(1);
      });
    });

    it("sends the toolbar search as the combined search param instead of user_email", async () => {
      const user = userEvent.setup();
      renderDashboard();

      await waitFor(() => {
        expect(screen.getByText("test@example.com")).toBeInTheDocument();
      });

      const searchedUserId = "a6f5c02b-0163-45ce-815f-f88d10e95686";
      await user.type(screen.getByPlaceholderText("Search by email or ID…"), searchedUserId);

      await waitFor(() => {
        const latest = userListCall.mock.calls[userListCall.mock.calls.length - 1];
        expect(latest[11]).toBe(searchedUserId);
      });
      const latest = userListCall.mock.calls[userListCall.mock.calls.length - 1];
      expect(latest[1]).toBeNull();
      expect(latest[4]).toBeNull();
      expect(latest[2]).toBe(1);
    });

    it("replaces the previous rows with the loading state while the search request is pending", async () => {
      renderDashboard();
      expect(await screen.findByText("test@example.com")).toBeInTheDocument();

      userListCall.mockReturnValue(new Promise(() => undefined));
      fireEvent.change(screen.getByPlaceholderText("Search by email or ID…"), { target: { value: "zzznomatch" } });

      expect(await screen.findByText("Loading users…")).toBeInTheDocument();
      expect(screen.queryByText("test@example.com")).not.toBeInTheDocument();
    });
  });
});
