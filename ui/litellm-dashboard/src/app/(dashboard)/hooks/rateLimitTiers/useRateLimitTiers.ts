import { useMutation, useQueryClient } from "@tanstack/react-query";

import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import { $api, fetchClient } from "@/lib/http/api";
import type { components } from "@/lib/http/schema";

export type RateLimitTier = components["schemas"]["LiteLLM_RateLimitTierTable"];
export type TierModelLimit = components["schemas"]["TierModelLimit"];
export type NewRateLimitTierBody = components["schemas"]["NewRateLimitTierRequest"];
export type OrganizationTierUsage = components["schemas"]["OrganizationTierUsageResponse"];
export type ModelTierUsage = components["schemas"]["ModelTierUsage"];
export type TierMetricUsage = components["schemas"]["TierMetricUsage"];

const TIER_LIST_PATH = "/rate_limit_tier/list";
const ORG_USAGE_PATH = "/rate_limit_tier/organization_usage";

export const useRateLimitTiers = () => {
  const { accessToken } = useAuthorized();
  return $api.useQuery("get", TIER_LIST_PATH, {}, { enabled: Boolean(accessToken) });
};

export const useOrganizationTierUsage = (organizationId: string) => {
  const { accessToken } = useAuthorized();
  return $api.useQuery(
    "get",
    ORG_USAGE_PATH,
    { params: { query: { organization_id: organizationId } } },
    { enabled: Boolean(accessToken && organizationId) },
  );
};

const useInvalidateTiers = () => {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["get", TIER_LIST_PATH] }),
      queryClient.invalidateQueries({ queryKey: ["get", ORG_USAGE_PATH] }),
    ]);
};

export interface SaveRateLimitTierParams {
  body: NewRateLimitTierBody;
  isNew: boolean;
}

export const useSaveRateLimitTier = () => {
  const invalidate = useInvalidateTiers();
  return useMutation<RateLimitTier | undefined, Error, SaveRateLimitTierParams>({
    mutationFn: async ({ body, isNew }) => {
      const { data } = isNew
        ? await fetchClient.POST("/rate_limit_tier/new", { body })
        : await fetchClient.POST("/rate_limit_tier/update", { body });
      return data;
    },
    onSuccess: invalidate,
  });
};

export const useDeleteRateLimitTier = () => {
  const invalidate = useInvalidateTiers();
  return useMutation<void, Error, string>({
    mutationFn: async (tierId) => {
      await fetchClient.POST("/rate_limit_tier/delete", { body: { tier_id: tierId } });
    },
    onSuccess: invalidate,
  });
};

export interface AssignRateLimitTierParams {
  organizationId: string;
  tierId: string | null;
}

export const useAssignRateLimitTier = () => {
  const invalidate = useInvalidateTiers();
  return useMutation<void, Error, AssignRateLimitTierParams>({
    mutationFn: async ({ organizationId, tierId }) => {
      await fetchClient.POST("/rate_limit_tier/assign", {
        body: { organization_id: organizationId, tier_id: tierId },
      });
    },
    onSuccess: invalidate,
  });
};

export type CallerOrganization = components["schemas"]["CallerOrganization"];

export const useMyRateLimitOrganizations = () => {
  const { accessToken } = useAuthorized();
  return $api.useQuery("get", "/rate_limit_tier/my_organizations", {}, { enabled: Boolean(accessToken) });
};

export interface SetOrganizationModelLimitsParams {
  organizationId: string;
  model: string;
  limits: TierModelLimit | null;
}

export const useSetOrganizationModelLimits = () => {
  const invalidate = useInvalidateTiers();
  return useMutation<void, Error, SetOrganizationModelLimitsParams>({
    mutationFn: async ({ organizationId, model, limits }) => {
      await fetchClient.POST("/rate_limit_tier/organization_limits", {
        body: { organization_id: organizationId, model, limits },
      });
    },
    onSuccess: invalidate,
  });
};
