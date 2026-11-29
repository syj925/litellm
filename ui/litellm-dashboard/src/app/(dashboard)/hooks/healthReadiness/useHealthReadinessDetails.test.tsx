import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useHealthReadinessDetails } from "./useHealthReadinessDetails";

vi.mock("@/components/networking", () => ({
  getProxyBaseUrl: () => "http://proxy.test",
  getGlobalLitellmHeaderName: () => "Authorization",
}));

const fetchMock = vi.fn();

const renderReadiness = (accessToken: string | null, userRole: string) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return renderHook(() => useHealthReadinessDetails(accessToken, userRole), { wrapper });
};

describe("useHealthReadinessDetails", () => {
  beforeEach(() => {
    fetchMock.mockReset().mockResolvedValue(Response.json({ status: "healthy", litellm_version: "1.0.0" }));
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it.each(["Admin", "Admin Viewer", "proxy_admin"])("loads the readiness details for a %s session", async (role) => {
    const { result } = renderReadiness("sk-session", role);
    await waitFor(() => expect(result.current.data?.litellm_version).toBe("1.0.0"));
    expect(fetchMock).toHaveBeenCalledWith(
      "http://proxy.test/health/readiness/details",
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: "Bearer sk-session" }) }),
    );
  });

  it.each(["Internal User", "Internal Viewer", "Org Admin", ""])(
    "never calls the admin-only route for a %s session",
    async (role) => {
      const { result } = renderReadiness("sk-session", role);
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(result.current.data).toBeUndefined();
      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it("stays idle without a session token", async () => {
    renderReadiness(null, "Admin");
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
