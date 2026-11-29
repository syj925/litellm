import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders, screen, waitFor } from "../../../tests/test-utils";
import SidebarAccountMenu from "./SidebarAccountMenu";

interface AuthMock {
  userId: string | null;
  userEmail: string | null;
  userRole: string;
  userRoleLabel: string;
  isViewOnly?: boolean;
  premiumUser: boolean;
  accessToken: string;
  loginMethod?: string | null;
}

let mockUseAuthorizedImpl: () => AuthMock = () => ({
  userId: "test-user-id",
  userEmail: "test@example.com",
  userRole: "Admin",
  userRoleLabel: "Admin",
  premiumUser: false,
  accessToken: "test-token",
});

const mockRouterPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockRouterPush }),
}));

let mockUseDisableShowPromptsImpl = () => false;
let mockUseDisableBouncingIconImpl = () => false;
let mockHealthDataImpl = (): { litellm_version?: string } | undefined => ({ litellm_version: "1.99.0" });

let mockGetLocalStorageItemImpl = (key: string): string | null => {
  if (key === "disableShowNewBadge") return null;
  if (key === "disableShowPrompts") return null;
  return null;
};

vi.mock("@/app/(dashboard)/hooks/useAuthorized", () => ({
  default: () => mockUseAuthorizedImpl(),
}));

let mockIsOrgAdmin = false;

vi.mock("@/app/(dashboard)/hooks/useIsOrgAdmin", () => ({
  default: () => mockIsOrgAdmin,
}));

vi.mock("@/app/(dashboard)/hooks/useDisableShowPrompts", () => ({
  useDisableShowPrompts: () => mockUseDisableShowPromptsImpl(),
}));

vi.mock("@/app/(dashboard)/hooks/useDisableBlogPosts", () => ({
  useDisableBlogPosts: () => false,
}));

vi.mock("@/app/(dashboard)/hooks/useDisableBouncingIcon", () => ({
  useDisableBouncingIcon: () => mockUseDisableBouncingIconImpl(),
}));

const rateLimits = vi.hoisted(() => ({
  organizations: [] as { organization_id: string; organization_alias: string | null; can_edit_limits: boolean }[],
  tierByOrganization: {} as Record<string, { tier_id: string; tier_alias: string | null }>,
}));

vi.mock("@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers", () => ({
  useMyRateLimitOrganizations: () => ({ data: rateLimits.organizations }),
  useOrganizationTierUsage: (organizationId: string) => {
    const tier = rateLimits.tierByOrganization[organizationId];
    return { data: organizationId && tier !== undefined ? { tier } : undefined };
  },
}));

const customerAuth = (): AuthMock => ({
  userId: "customer-id",
  userEmail: "owner@example.com",
  userRole: "Internal User",
  userRoleLabel: "Internal User",
  isViewOnly: false,
  premiumUser: false,
  accessToken: "test-token",
});

const trialOrganization = { organization_id: "org-1", organization_alias: "Trial org", can_edit_limits: true };

vi.mock("@/app/(dashboard)/hooks/healthReadiness/useHealthReadinessDetails", () => ({
  useHealthReadinessDetails: () => ({ data: mockHealthDataImpl() }),
}));

vi.mock("@/utils/localStorageUtils", () => ({
  LOCAL_STORAGE_EVENT: "local-storage-change",
  getLocalStorageItem: (key: string) => mockGetLocalStorageItemImpl(key),
  setLocalStorageItem: vi.fn(),
  removeLocalStorageItem: vi.fn(),
  emitLocalStorageChange: vi.fn(),
}));

describe("SidebarAccountMenu", () => {
  const mockOnLogout = vi.fn();

  const getAccountTrigger = () => screen.getByRole("button", { name: /account menu/i });

  const openMenu = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(getAccountTrigger());
    await waitFor(() => {
      expect(screen.getByTestId("sidebar-account-menu-panel")).toBeInTheDocument();
    });
  };

  beforeEach(() => {
    vi.clearAllMocks();
    mockUseAuthorizedImpl = () => ({
      userId: "test-user-id",
      userEmail: "test@example.com",
      userRole: "Admin",
      userRoleLabel: "Admin",
      premiumUser: false,
      accessToken: "test-token",
    });
    mockIsOrgAdmin = false;
    rateLimits.organizations = [];
    rateLimits.tierByOrganization = {};
    mockUseDisableShowPromptsImpl = () => false;
    mockUseDisableBouncingIconImpl = () => false;
    mockHealthDataImpl = () => ({ litellm_version: "1.99.0" });
    mockGetLocalStorageItemImpl = (key: string): string | null => {
      if (key === "disableShowNewBadge") return null;
      if (key === "disableShowPrompts") return null;
      return null;
    };
  });

  it("should render the account trigger with initials", () => {
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    expect(getAccountTrigger()).toBeInTheDocument();
    expect(screen.getByText("TE")).toBeInTheDocument();
  });

  it("should render only the avatar (no name/role) when collapsed", () => {
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} collapsed />);
    expect(getAccountTrigger()).toBeInTheDocument();
    expect(screen.getByText("TE")).toBeInTheDocument();
    expect(screen.queryByText("Admin")).not.toBeInTheDocument();
    expect(screen.queryByText("test@example.com")).not.toBeInTheDocument();
  });

  it("should show email, user ID, and role when the menu is opened", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    expect(screen.getAllByText("test@example.com").length).toBeGreaterThan(0);
    expect(screen.getByText("test-user-id")).toBeInTheDocument();
    expect(screen.getAllByText("Admin").length).toBeGreaterThan(0);
  });

  it("labels a customer org admin as Organization admin, never Internal User", async () => {
    const user = userEvent.setup();
    mockIsOrgAdmin = true;
    mockUseAuthorizedImpl = () => ({
      userId: "customer-id",
      userEmail: "owner@example.com",
      userRole: "Internal User",
      userRoleLabel: "Internal User",
      isViewOnly: false,
      premiumUser: false,
      accessToken: "test-token",
    });

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.getAllByText("Organization admin").length).toBeGreaterThan(0);
    expect(screen.queryByText("Internal User")).not.toBeInTheDocument();
    expect(getAccountTrigger()).not.toHaveAccessibleName(/Internal User/);
  });

  it("labels a customer without org admin rights by view access", async () => {
    const user = userEvent.setup();
    mockUseAuthorizedImpl = () => ({
      userId: "viewer-id",
      userEmail: "viewer@example.com",
      userRole: "Internal Viewer",
      userRoleLabel: "Internal Viewer",
      isViewOnly: true,
      premiumUser: false,
      accessToken: "test-token",
    });

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.getAllByText("Viewer").length).toBeGreaterThan(0);
    expect(screen.queryByText("Internal Viewer")).not.toBeInTheDocument();
  });

  it("keeps the admin label for an admin who also administers an organization", async () => {
    const user = userEvent.setup();
    mockIsOrgAdmin = true;

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.getAllByText("Admin").length).toBeGreaterThan(0);
    expect(screen.queryByText("Organization admin")).not.toBeInTheDocument();
  });

  it("should display Standard tier for non-premium users", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    expect(screen.getByText("Standard")).toBeInTheDocument();
  });

  it("shows a customer their organization's rate-limit tier instead of the license plan", async () => {
    const user = userEvent.setup();
    mockUseAuthorizedImpl = customerAuth;
    rateLimits.organizations = [trialOrganization];
    rateLimits.tierByOrganization = { "org-1": { tier_id: "tier-trial", tier_alias: "Trial" } };

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.getByText("Tier")).toBeInTheDocument();
    expect(screen.getByText("Trial")).toBeInTheDocument();
    expect(screen.queryByText("Standard")).not.toBeInTheDocument();
  });

  it("falls back to the tier id when the customer's tier has no alias", async () => {
    const user = userEvent.setup();
    mockUseAuthorizedImpl = customerAuth;
    rateLimits.organizations = [trialOrganization];
    rateLimits.tierByOrganization = { "org-1": { tier_id: "tier-trial", tier_alias: null } };

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.getByText("tier-trial")).toBeInTheDocument();
  });

  it.each([
    ["the organization is on no tier", [trialOrganization]],
    ["the customer is in no organization", []],
    [
      "the session is not bound to a single organization",
      [trialOrganization, { ...trialOrganization, organization_id: "org-2" }],
    ],
  ])("hides the Tier row from a customer when %s", async (_, organizations) => {
    const user = userEvent.setup();
    mockUseAuthorizedImpl = customerAuth;
    rateLimits.organizations = organizations;
    rateLimits.tierByOrganization =
      organizations.length > 1 ? { "org-1": { tier_id: "tier-trial", tier_alias: "Trial" } } : {};

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.queryByText("Tier")).not.toBeInTheDocument();
    expect(screen.queryByText("Standard")).not.toBeInTheDocument();
    expect(screen.queryByText("Trial")).not.toBeInTheDocument();
  });

  it("keeps the license plan for an admin even when they belong to an organization on a tier", async () => {
    const user = userEvent.setup();
    rateLimits.organizations = [trialOrganization];
    rateLimits.tierByOrganization = { "org-1": { tier_id: "tier-trial", tier_alias: "Trial" } };

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.getByText("Standard")).toBeInTheDocument();
    expect(screen.queryByText("Trial")).not.toBeInTheDocument();
  });

  it("offers a customer no display toggles and no LiteLLM header", async () => {
    const user = userEvent.setup();
    mockUseAuthorizedImpl = customerAuth;

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByText("LiteLLM")).not.toBeInTheDocument();
    expect(screen.queryByTitle("Thanks for using LiteLLM!")).not.toBeInTheDocument();
  });

  it("names the full email on the expanded trigger so a truncated address can be read", () => {
    mockUseAuthorizedImpl = () => ({ ...customerAuth(), userEmail: "a-very-long-address-for-truncation@example.com" });

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    expect(getAccountTrigger()).toHaveAttribute("title", "a-very-long-address-for-truncation@example.com");
  });

  it("offers an admin every display toggle", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    expect(screen.getByLabelText("Toggle hide new feature indicators")).toBeInTheDocument();
    expect(screen.getByLabelText("Toggle hide all prompts")).toBeInTheDocument();
    expect(screen.getByLabelText("Toggle hide blog posts")).toBeInTheDocument();
    expect(screen.getByLabelText("Toggle hide bouncing icon")).toBeInTheDocument();
  });

  it("should display Premium tier for premium users", async () => {
    const user = userEvent.setup();
    mockUseAuthorizedImpl = () => ({
      userId: "test-user-id",
      userEmail: "test@example.com",
      userRole: "Admin",
      userRoleLabel: "Admin",
      premiumUser: true,
      accessToken: "test-token",
    });

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    expect(screen.getByText("Premium")).toBeInTheDocument();
  });

  it("should render a clickable version badge linking to the release notes", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    const versionLink = screen.getByRole("link", { name: /v1\.99\.0/ });
    expect(versionLink).toHaveAttribute("href", "https://docs.litellm.ai/release_notes");
    expect(versionLink).toHaveAttribute("target", "_blank");
  });

  it("should not render the version badge when the version is unavailable", async () => {
    const user = userEvent.setup();
    mockHealthDataImpl = () => undefined;
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    expect(screen.queryByRole("link", { name: /^v/ })).not.toBeInTheDocument();
  });

  it("should show the bouncing icon by default", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);
    expect(screen.getByTitle("Thanks for using LiteLLM!")).toBeInTheDocument();
  });

  it("should hide the bouncing icon when Hide Bouncing Icon is enabled", async () => {
    const user = userEvent.setup();
    mockUseDisableBouncingIconImpl = () => true;
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);
    expect(screen.queryByTitle("Thanks for using LiteLLM!")).not.toBeInTheDocument();
  });

  it("wires the email row to the shared copy button", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    await openMenu(user);

    const copyButton = screen.getByRole("button", { name: "Copy email" });
    await user.click(copyButton);

    expect(writeText).toHaveBeenCalledWith("test@example.com");
    await waitFor(() => expect(copyButton.querySelector(".lucide-check")).toBeInTheDocument());
  });

  it("should call onLogout when logout is clicked", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    await user.click(screen.getByRole("button", { name: /logout/i }));

    expect(mockOnLogout).toHaveBeenCalledTimes(1);
  });

  it("should navigate to the change-password page for username/password sessions", async () => {
    mockUseAuthorizedImpl = () => ({
      userId: "test-user-id",
      userEmail: "test@example.com",
      userRole: "Admin",
      userRoleLabel: "Admin",
      premiumUser: false,
      accessToken: "test-token",
      loginMethod: "username_password",
    });
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    await user.click(screen.getByRole("button", { name: /change password/i }));

    expect(mockRouterPush).toHaveBeenCalledWith(expect.stringContaining("change-password"));
  });

  it("should hide the change-password entry for SSO sessions", async () => {
    mockUseAuthorizedImpl = () => ({
      userId: "test-user-id",
      userEmail: "test@example.com",
      userRole: "Admin",
      userRoleLabel: "Admin",
      premiumUser: false,
      accessToken: "test-token",
      loginMethod: "sso",
    });
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    expect(screen.queryByRole("button", { name: /change password/i })).not.toBeInTheDocument();
  });

  it("should toggle hide new feature indicators on", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    const toggle = screen.getByLabelText("Toggle hide new feature indicators");
    expect(toggle).not.toBeChecked();

    await user.click(toggle);

    const localStorageUtils = vi.mocked(await import("@/utils/localStorageUtils"));
    expect(localStorageUtils.setLocalStorageItem).toHaveBeenCalledWith("disableShowNewBadge", "true");
    expect(localStorageUtils.emitLocalStorageChange).toHaveBeenCalledWith("disableShowNewBadge");
  });

  it("should toggle hide new feature indicators off", async () => {
    const user = userEvent.setup();
    mockGetLocalStorageItemImpl = (key: string): string | null => {
      if (key === "disableShowNewBadge") return "true";
      return null;
    };

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    const toggle = screen.getByLabelText("Toggle hide new feature indicators");
    expect(toggle).toBeChecked();

    await user.click(toggle);

    const localStorageUtils = vi.mocked(await import("@/utils/localStorageUtils"));
    expect(localStorageUtils.removeLocalStorageItem).toHaveBeenCalledWith("disableShowNewBadge");
    expect(localStorageUtils.emitLocalStorageChange).toHaveBeenCalledWith("disableShowNewBadge");
  });

  it("should toggle hide all prompts on", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    const toggle = screen.getByLabelText("Toggle hide all prompts");
    expect(toggle).not.toBeChecked();

    await user.click(toggle);

    const localStorageUtils = vi.mocked(await import("@/utils/localStorageUtils"));
    expect(localStorageUtils.setLocalStorageItem).toHaveBeenCalledWith("disableShowPrompts", "true");
    expect(localStorageUtils.emitLocalStorageChange).toHaveBeenCalledWith("disableShowPrompts");
  });

  it("should initialize hide new feature indicators from localStorage", async () => {
    const user = userEvent.setup();
    mockGetLocalStorageItemImpl = (key: string): string | null => {
      if (key === "disableShowNewBadge") return "true";
      return null;
    };

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    const toggle = screen.getByLabelText("Toggle hide new feature indicators");
    expect(toggle).toBeChecked();
  });

  it("should show Account in the trigger for the default placeholder user id", () => {
    mockUseAuthorizedImpl = () => ({
      userId: "default_user_id",
      userEmail: null,
      userRole: "Admin",
      userRoleLabel: "Admin",
      premiumUser: false,
      accessToken: "test-token",
    });
    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);
    expect(screen.getByText("Account")).toBeInTheDocument();
  });

  it("should display a dash when email is unavailable", async () => {
    const user = userEvent.setup();
    mockUseAuthorizedImpl = () => ({
      userId: "test-user-id",
      userEmail: null,
      userRole: "Admin",
      userRoleLabel: "Admin",
      premiumUser: false,
      accessToken: "test-token",
    });

    renderWithProviders(<SidebarAccountMenu onLogout={mockOnLogout} />);

    await openMenu(user);

    expect(screen.getByText("-")).toBeInTheDocument();
  });
});
