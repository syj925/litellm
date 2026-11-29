import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useOrganizations } from "@/app/(dashboard)/hooks/organizations/useOrganizations";
import { getProxyBaseUrl, type Organization } from "@/components/networking";
import { registerAuthTokenGetter, registerBaseUrlGetter } from "@/lib/http/runtime";
import { chooseSelectOption } from "../../../tests/test-utils";
import InviteMemberModal, { InviteTeammateButton } from "./InviteMemberModal";

const fetchSpy = vi.hoisted(() => {
  const spy = vi.fn<(request: Request) => Promise<Response>>();
  vi.stubGlobal("fetch", spy);
  return spy;
});

vi.mock("@/components/networking", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/networking")>()),
  getProxyBaseUrl: vi.fn(),
}));

vi.mock("@/app/(dashboard)/hooks/organizations/useOrganizations", () => ({
  useOrganizations: vi.fn(),
}));

const jsonResponse = (body: unknown, status: number) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const inviteCreated = () =>
  jsonResponse({ user_id: "new-user-1", invitation_id: "inv-42", expires_at: "2030-01-08T00:00:00Z" }, 201);

const acme = { organization_id: "org-acme", organization_alias: "Acme" };
const globex = { organization_id: "org-globex", organization_alias: "Globex" };

const orgWithMember = (org: typeof acme, userId: string, role: string) =>
  ({ ...org, members: [{ user_id: userId, user_role: role }] }) as unknown as Organization;

const withProviders = (ui: React.ReactElement) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      {ui}
    </QueryClientProvider>,
  );

const renderModal = (organizations = [acme], onInvited = vi.fn()) =>
  withProviders(<InviteMemberModal open onClose={vi.fn()} organizations={organizations} onInvited={onInvited} />);

const sendInvite = async (user: ReturnType<typeof userEvent.setup>, email: string) => {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: email } });
  await user.click(screen.getByRole("button", { name: "Send invite" }));
};

const postedInvite = async () => {
  await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
  const request = fetchSpy.mock.calls[0][0];
  expect(request.method).toBe("POST");
  expect(new URL(request.url).pathname).toBe("/organization/member_invite");
  return request.json();
};

describe("InviteMemberModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    fetchSpy.mockReset();
    registerBaseUrlGetter(() => "");
    registerAuthTokenGetter(() => null);
    vi.mocked(getProxyBaseUrl).mockReturnValue("http://localhost:4000");
  });

  it("posts the organization, email and chosen role", async () => {
    fetchSpy.mockResolvedValue(inviteCreated());
    const user = userEvent.setup();
    renderModal();

    expect(screen.queryByLabelText("Organization")).not.toBeInTheDocument();
    await chooseSelectOption(user, screen.getByLabelText("Role"), "Viewer");
    await sendInvite(user, "teammate@example.com");

    expect(await postedInvite()).toStrictEqual({
      organization_id: "org-acme",
      email: "teammate@example.com",
      role: "viewer",
    });
  });

  it("invites as a member unless another role is picked", async () => {
    fetchSpy.mockResolvedValue(inviteCreated());
    const user = userEvent.setup();
    renderModal();

    await sendInvite(user, "teammate@example.com");

    expect(await postedInvite()).toMatchObject({ role: "member" });
  });

  it("lets an admin of several organizations pick which one the invite is for", async () => {
    fetchSpy.mockResolvedValue(inviteCreated());
    const user = userEvent.setup();
    renderModal([acme, globex]);

    await chooseSelectOption(user, screen.getByLabelText("Organization"), "Globex");
    await sendInvite(user, "teammate@example.com");

    expect(await postedInvite()).toMatchObject({ organization_id: "org-globex" });
  });

  it("shows the onboarding link under the server root path once the invite is created", async () => {
    vi.mocked(getProxyBaseUrl).mockReturnValue("https://gateway.example.test/llm");
    fetchSpy.mockResolvedValue(inviteCreated());
    const onInvited = vi.fn();
    const user = userEvent.setup();
    renderModal([acme], onInvited);

    await sendInvite(user, "teammate@example.com");

    const link = await screen.findByRole("textbox", { name: "Invitation link" });
    expect(link).toHaveValue("https://gateway.example.test/llm/ui/onboarding?invitation_id=inv-42");
    expect(screen.queryByText("new-user-1")).not.toBeInTheDocument();
    expect(onInvited).toHaveBeenCalledTimes(1);
  });

  it("tells the customer to send the link to their teammate, without proxy wording", async () => {
    fetchSpy.mockResolvedValue(inviteCreated());
    const user = userEvent.setup();
    renderModal([acme]);

    await sendInvite(user, "teammate@example.com");

    expect(
      await screen.findByText("Send this link to your teammate so they can set a password and join your organization."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/proxy/i)).not.toBeInTheDocument();
  });

  it("shows the server's reason when the invite is refused and keeps the form open", async () => {
    const reason = "This email already has an account and can't be invited";
    fetchSpy.mockResolvedValue(jsonResponse({ detail: { error: reason } }, 409));
    const onInvited = vi.fn();
    const user = userEvent.setup();
    renderModal([acme], onInvited);

    await sendInvite(user, "taken@example.com");

    expect(await screen.findByRole("alert")).toHaveTextContent(reason);
    expect(screen.getByRole("button", { name: "Send invite" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Invitation link" })).not.toBeInTheDocument();
    expect(onInvited).not.toHaveBeenCalled();
  });
});

describe("InviteTeammateButton", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    fetchSpy.mockReset();
    registerBaseUrlGetter(() => "");
    registerAuthTokenGetter(() => null);
    vi.mocked(getProxyBaseUrl).mockReturnValue("http://localhost:4000");
  });

  const withOrganizations = (organizations: Organization[] | undefined) =>
    vi.mocked(useOrganizations).mockReturnValue({ data: organizations } as ReturnType<typeof useOrganizations>);

  it("is hidden for a user who administers no organization", () => {
    withOrganizations([orgWithMember(acme, "user-1", "internal_user"), orgWithMember(globex, "user-2", "org_admin")]);
    withProviders(<InviteTeammateButton userId="user-1" />);

    expect(screen.queryByRole("button", { name: "Invite teammate" })).not.toBeInTheDocument();
  });

  it("is hidden while organizations are unknown", () => {
    withOrganizations(undefined);
    withProviders(<InviteTeammateButton userId="user-1" />);

    expect(screen.queryByRole("button", { name: "Invite teammate" })).not.toBeInTheDocument();
  });

  it("invites into the only organization the user administers", async () => {
    withOrganizations([orgWithMember(acme, "user-1", "internal_user"), orgWithMember(globex, "user-1", "org_admin")]);
    fetchSpy.mockResolvedValue(inviteCreated());
    const user = userEvent.setup();
    withProviders(<InviteTeammateButton userId="user-1" />);

    await user.click(screen.getByRole("button", { name: "Invite teammate" }));
    expect(await screen.findByRole("dialog", { name: "Invite a teammate" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Organization")).not.toBeInTheDocument();
    await sendInvite(user, "teammate@example.com");

    expect(await postedInvite()).toMatchObject({ organization_id: "org-globex" });
  });
});
