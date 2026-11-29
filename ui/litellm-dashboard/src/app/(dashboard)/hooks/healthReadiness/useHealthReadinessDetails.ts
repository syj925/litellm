import { useQuery, UseQueryResult } from "@tanstack/react-query";
import { getGlobalLitellmHeaderName, getProxyBaseUrl } from "@/components/networking";
import { isProxyDashboardRole } from "@/utils/dashboardAccess";
import { createQueryKeys } from "../common/queryKeysFactory";

const healthReadinessDetailsKeys = createQueryKeys("healthReadinessDetails");

export interface HealthReadinessDetailsResponse {
  status: string;
  db?: string;
  cache?: unknown;
  litellm_version?: string;
  success_callbacks?: string[];
  use_aiohttp_transport?: boolean;
  log_level?: string;
  is_detailed_debug?: boolean;
  show_no_redis_warning?: boolean;
  show_env_credential_login_warning?: boolean;
}

const fetchHealthReadinessDetails = async (accessToken: string): Promise<HealthReadinessDetailsResponse> => {
  const baseUrl = getProxyBaseUrl();
  const response = await fetch(`${baseUrl}/health/readiness/details`, {
    method: "GET",
    headers: {
      [getGlobalLitellmHeaderName()]: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
  });
  if (!response.ok) {
    throw new Error(`Failed to fetch health readiness details: ${response.statusText}`);
  }
  return response.json();
};

/**
 * Fetches the proxy-admin-only detailed readiness payload. The query stays
 * disabled without a token or for any other role, and `data` is undefined;
 * consumers treat that as "details unavailable" rather than an error.
 */
export const useHealthReadinessDetails = (
  accessToken: string | null | undefined,
  userRole: string | null | undefined,
): UseQueryResult<HealthReadinessDetailsResponse> => {
  return useQuery<HealthReadinessDetailsResponse>({
    queryKey: healthReadinessDetailsKeys.detail("readiness"),
    queryFn: () => fetchHealthReadinessDetails(accessToken!),
    enabled: Boolean(accessToken) && isProxyDashboardRole(userRole ?? ""),
    staleTime: 5 * 60 * 1000,
    // The response feeds a passive navbar tag and a debug banner — a failed
    // call (e.g. expired token → 401) shouldn't fan out into three retries.
    retry: false,
  });
};
