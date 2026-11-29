import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { registerAuthTokenGetter, registerBaseUrlGetter } from "@/lib/http/runtime";
import SignupPage from "./SignupPage";

const fetchSpy = vi.hoisted(() => {
  const spy = vi.fn<(request: Request) => Promise<Response>>();
  vi.stubGlobal("fetch", spy);
  return spy;
});

const mockLocationReplace = vi.fn();

vi.mock("@/app/(dashboard)/hooks/uiConfig/useUIConfig", () => ({
  useUIConfig: vi.fn(),
}));

vi.mock("@/utils/cookieUtils", () => ({
  clearTokenCookies: vi.fn(),
  storeLoginToken: vi.fn(),
  getCookieFromDocument: vi.fn(() => null),
}));

vi.mock("@/utils/jwtUtils", () => ({
  isJwtExpired: vi.fn(() => true),
}));

import { useUIConfig } from "@/app/(dashboard)/hooks/uiConfig/useUIConfig";
import type { UiPasswordPolicy } from "@/components/networking";
import { setServerRootPath } from "@/lib/serverRootPath";
import { clearTokenCookies, getCookieFromDocument, storeLoginToken } from "@/utils/cookieUtils";
import { isJwtExpired } from "@/utils/jwtUtils";

const PASSWORD = "Correct-Horse-9";
const originalLocation = window.location;

const jsonResponse = (body: unknown, status: number, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });

const proxyError = (message: string, status: number, headers: Record<string, string> = {}) =>
  jsonResponse({ error: { message, type: "auth_error", param: null, code: String(status) } }, status, headers);

const withSignupFlag = (
  selfSignupEnabled: boolean,
  { passwordPolicy = null, isLoading = false }: { passwordPolicy?: UiPasswordPolicy | null; isLoading?: boolean } = {},
) =>
  vi.mocked(useUIConfig).mockReturnValue({
    data: {
      server_root_path: "/",
      proxy_base_url: null,
      auto_redirect_to_sso: false,
      admin_ui_disabled: false,
      sso_configured: false,
      self_signup_enabled: selfSignupEnabled,
      password_policy: passwordPolicy,
    },
    isLoading,
  } as ReturnType<typeof useUIConfig>);

const renderPage = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <SignupPage />
    </QueryClientProvider>,
  );

const fillForm = (email: string, password: string, confirmPassword: string) => {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: email } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: confirmPassword } });
};

const submit = async (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole("button", { name: "Create account" }));

describe("SignupPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    fetchSpy.mockReset();
    registerBaseUrlGetter(() => "");
    registerAuthTokenGetter(() => null);
    vi.mocked(getCookieFromDocument).mockReturnValue(null);
    vi.mocked(isJwtExpired).mockReturnValue(true);
    withSignupFlag(true);
    Object.defineProperty(window, "location", {
      value: {
        ...originalLocation,
        href: "http://localhost:3000/ui/signup/",
        pathname: "/ui/signup/",
        replace: mockLocationReplace,
      },
      writable: true,
    });
  });

  afterEach(() => {
    Object.defineProperty(window, "location", { value: originalLocation, writable: true });
    setServerRootPath("/");
  });

  it("shows that sign-up is unavailable and no form when the flag is off", () => {
    withSignupFlag(false);
    renderPage();

    expect(screen.getByText("Sign-up isn't available")).toBeInTheDocument();
    expect(screen.getByText("Contact the administrator for access.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/ui/login/");
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create account" })).not.toBeInTheDocument();
  });

  it("posts the email and password, stores the new session and follows the server's redirect", async () => {
    fetchSpy.mockResolvedValue(
      jsonResponse({ redirect_url: "http://localhost:4000/ui?login=success", token: "new-session-jwt" }, 201),
    );
    const user = userEvent.setup();
    renderPage();

    fillForm("new@example.com", PASSWORD, PASSWORD);
    await submit(user);

    await waitFor(() => expect(window.location.href).toBe("http://localhost:4000/ui?login=success"));
    const request = fetchSpy.mock.calls[0][0];
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe("/onboarding/signup");
    expect(await request.json()).toStrictEqual({ email: "new@example.com", password: PASSWORD });
    expect(storeLoginToken).toHaveBeenCalledWith("new-session-jwt");
    expect(vi.mocked(clearTokenCookies).mock.invocationCallOrder[0]).toBeLessThan(
      vi.mocked(storeLoginToken).mock.invocationCallOrder[0],
    );
  });

  it("says the email is taken and offers sign-in exactly once when the email is taken", async () => {
    fetchSpy.mockResolvedValue(proxyError("An account with this email already exists. Sign in instead.", 409));
    const user = userEvent.setup();
    renderPage();

    fillForm("taken@example.com", PASSWORD, PASSWORD);
    await submit(user);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("An account with this email already exists.");
    expect(alert.textContent?.match(/sign in/gi)).toHaveLength(1);
    expect(within(alert).getByRole("link", { name: "Sign in instead" })).toHaveAttribute("href", "/ui/login/");
    expect(storeLoginToken).not.toHaveBeenCalled();
  });

  it("shows the throttle message without a sign-in link when sign-ups are rate limited", async () => {
    const message = "Too many sign-up attempts. Try again later.";
    fetchSpy.mockResolvedValue(proxyError(message, 429, { "Retry-After": "3600" }));
    const user = userEvent.setup();
    renderPage();

    fillForm("new@example.com", PASSWORD, PASSWORD);
    await submit(user);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(message);
    expect(within(alert).queryByRole("link")).not.toBeInTheDocument();
    expect(storeLoginToken).not.toHaveBeenCalled();
  });

  it("blocks submit when the passwords don't match", async () => {
    const user = userEvent.setup();
    renderPage();

    fillForm("new@example.com", PASSWORD, `${PASSWORD}x`);
    await submit(user);

    expect(await screen.findByText("Passwords don't match")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("sends a visitor who already has a valid session to the dashboard", async () => {
    vi.mocked(getCookieFromDocument).mockReturnValue("live-session");
    vi.mocked(isJwtExpired).mockReturnValue(false);
    renderPage();

    await waitFor(() => expect(mockLocationReplace).toHaveBeenCalledWith("/ui/"));
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
  });

  it("keeps the server root path when sending a signed-in visitor to the dashboard", async () => {
    vi.mocked(getCookieFromDocument).mockReturnValue("live-session");
    vi.mocked(isJwtExpired).mockReturnValue(false);
    setServerRootPath("/litellm");
    renderPage();

    await waitFor(() => expect(mockLocationReplace).toHaveBeenCalledWith("/litellm/ui/"));
  });

  it("waits for the UI config before redirecting a signed-in visitor", () => {
    vi.mocked(getCookieFromDocument).mockReturnValue("live-session");
    vi.mocked(isJwtExpired).mockReturnValue(false);
    withSignupFlag(true, { isLoading: true });
    renderPage();

    expect(mockLocationReplace).not.toHaveBeenCalled();
  });

  it("describes the password policy the server enforces", () => {
    withSignupFlag(true, {
      passwordPolicy: {
        min_length: 16,
        require_uppercase: false,
        require_lowercase: true,
        require_numbers: true,
        require_special_characters: false,
      },
    });
    renderPage();

    expect(screen.getByText("At least 16 characters, with a lowercase letter and a number")).toBeInTheDocument();
  });

  it("describes every required character class when the policy asks for all of them", () => {
    withSignupFlag(true, {
      passwordPolicy: {
        min_length: 12,
        require_uppercase: true,
        require_lowercase: true,
        require_numbers: true,
        require_special_characters: true,
      },
    });
    renderPage();

    expect(
      screen.getByText("At least 12 characters, with upper and lower case letters, a number and a symbol"),
    ).toBeInTheDocument();
  });

  it("falls back to a generic password hint when the server sends no policy", () => {
    renderPage();

    expect(screen.getByText("Must meet the password policy set by your administrator")).toBeInTheDocument();
  });
});
