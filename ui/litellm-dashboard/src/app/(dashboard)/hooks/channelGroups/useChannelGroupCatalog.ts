import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import { $api } from "@/lib/http/api";
import type { components } from "@/lib/http/schema";

export type ChannelGroupCatalog = components["schemas"]["ChannelGroupCatalog"];
export type ChannelGroupCatalogEntry = components["schemas"]["ChannelGroupCatalogEntry"];

export const CHANNEL_GROUP_CATALOG_PATH = "/channel_group/catalog";

export const useChannelGroupCatalog = () => {
  const { accessToken } = useAuthorized();
  return $api.useQuery("get", CHANNEL_GROUP_CATALOG_PATH, {}, { enabled: Boolean(accessToken) });
};
