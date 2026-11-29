import { useMutation, useQueryClient } from "@tanstack/react-query";

import { fetchClient } from "@/lib/http/api";

import { CHANNEL_GROUP_CATALOG_PATH } from "../channelGroups/useChannelGroupCatalog";
import { organizationKeys } from "./useOrganizations";

export interface SetOrganizationDiscountParams {
  readonly organizationId: string;
  readonly discountMultiplier: number;
}

export const useSetOrganizationDiscount = () => {
  const queryClient = useQueryClient();
  return useMutation<void, Error, SetOrganizationDiscountParams>({
    mutationFn: async ({ organizationId, discountMultiplier }) => {
      await fetchClient.POST("/organization/discount", {
        body: { organization_id: organizationId, discount_multiplier: discountMultiplier },
      });
    },
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: organizationKeys.all }),
        queryClient.invalidateQueries({ queryKey: ["get", CHANNEL_GROUP_CATALOG_PATH] }),
      ]).then(() => undefined),
  });
};
