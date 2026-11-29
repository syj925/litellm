import { useMutation, useQueryClient } from "@tanstack/react-query";

import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import { $api, fetchClient } from "@/lib/http/api";
import type { components } from "@/lib/http/schema";
import { isProxyAdminTierRole } from "@/utils/roles";

import { CHANNEL_GROUP_CATALOG_PATH } from "./useChannelGroupCatalog";

export type ChannelGroup = components["schemas"]["ChannelGroupAdminView"];
export type NewChannelGroupBody = components["schemas"]["NewChannelGroupRequest"];
export type UpdateChannelGroupBody = components["schemas"]["UpdateChannelGroupRequest"];

const CHANNEL_GROUP_LIST_PATH = "/channel_group/list";

export const useChannelGroups = () => {
  const { accessToken, userRole } = useAuthorized();
  return $api.useQuery(
    "get",
    CHANNEL_GROUP_LIST_PATH,
    {},
    { enabled: Boolean(accessToken) && isProxyAdminTierRole(userRole ?? "") },
  );
};

const useInvalidateChannelGroups = () => {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["get", CHANNEL_GROUP_LIST_PATH] }),
      queryClient.invalidateQueries({ queryKey: ["get", CHANNEL_GROUP_CATALOG_PATH] }),
    ]);
};

export type SaveChannelGroupParams =
  | { readonly kind: "create"; readonly body: NewChannelGroupBody }
  | { readonly kind: "update"; readonly body: UpdateChannelGroupBody };

export const useSaveChannelGroup = () => {
  const invalidate = useInvalidateChannelGroups();
  return useMutation<void, Error, SaveChannelGroupParams>({
    mutationFn: async (params) => {
      if (params.kind === "create") {
        await fetchClient.POST("/channel_group/new", { body: params.body });
        return;
      }
      await fetchClient.POST("/channel_group/update", { body: params.body });
    },
    onSuccess: invalidate,
  });
};

export const useDeleteChannelGroup = () => {
  const invalidate = useInvalidateChannelGroups();
  return useMutation<void, Error, string>({
    mutationFn: async (groupId) => {
      await fetchClient.POST("/channel_group/delete", { body: { group_id: groupId } });
    },
    onSuccess: invalidate,
  });
};
