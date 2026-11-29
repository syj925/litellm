import type { ChannelGroupCatalogEntry } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroupCatalog";
import { hasAllModelsSentinel } from "@/components/key_team_helpers/fetch_available_models_team_key";
import { isProxyAdminRole } from "@/utils/roles";

export const toggleChannelGroup = (accessGroups: readonly string[], groupId: string, selected: boolean): string[] => {
  if (!selected) return accessGroups.filter((group) => group !== groupId);
  return accessGroups.includes(groupId) ? [...accessGroups] : [...accessGroups, groupId];
};

export const legacyAccessGroups = (accessGroups: readonly string[], channelGroupIds: ReadonlySet<string>): string[] =>
  accessGroups.filter((group) => !channelGroupIds.has(group));

export const keyNeedsChannelGroup = (userRole: string | null, groups: readonly ChannelGroupCatalogEntry[]): boolean =>
  !isProxyAdminRole(userRole ?? "") && groups.some((group) => group.model_names.length > 0);

export const modelsOfferedInGroup = (
  models: readonly string[],
  group: ChannelGroupCatalogEntry | undefined,
): string[] =>
  group === undefined
    ? [...models]
    : models.filter((model) => hasAllModelsSentinel([model]) || group.model_names.includes(model));
