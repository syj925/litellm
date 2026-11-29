import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useHealthReadinessDetails } from "./useHealthReadinessDetails";

vi.mock("@/components/networking", () => ({
  getProxyBaseUrl: () => "http://proxy.test",
  getGlobalLitellmHeaderName: () => "Authorization",
}));

const renderReadiness = (userRole: string | null) => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderHook(() => useHealthReadinessDetails("sk-session", userRole), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });
};

const readinessRequests = (fetchSpy: ReturnType<typeof vi.spyOn>) =>
  fetchSpy.mock.calls.filter(([url]) => String(url).endsWith("/health/readiness/details"));

describe("useHealthReadinessDetails", () => {
  afterEach(() => vi.restoreAllMocks());

  it.each(["Internal User", "Internal Viewer", "Org Admin", null])(
    "never calls the admin-only readiness route for a %s session",
    async (userRole) => {
      const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(Response.json({ status: "healthy" }));

      const { result } = renderReadiness(userRole);
      await act(async () => {});

      expect(readinessRequests(fetchSpy)).toHaveLength(0);
      expect(result.current.data).toBeUndefined();
    },
  );

  it.each(["Admin", "Admin Viewer"])("loads readiness details for a %s session", async (userRole) => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(Response.json({ status: "healthy", litellm_version: "1.2.3" }));

    const { result } = renderReadiness(userRole);

    await waitFor(() => expect(result.current.data?.litellm_version).toBe("1.2.3"));
    expect(readinessRequests(fetchSpy)).toHaveLength(1);
  });
});
