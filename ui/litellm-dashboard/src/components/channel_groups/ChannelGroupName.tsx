"use client";

import { useChannelGroupCatalog } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroupCatalog";

export const ChannelGroupName = ({
  groupId,
  fallback,
}: {
  readonly groupId: string | null | undefined;
  readonly fallback: string;
}) => {
  const { data } = useChannelGroupCatalog();
  if (!groupId) return <>{fallback}</>;
  return <>{data?.groups.find((group) => group.group_id === groupId)?.display_name ?? groupId}</>;
};
