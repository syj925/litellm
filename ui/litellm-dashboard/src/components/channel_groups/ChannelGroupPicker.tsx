"use client";

import React from "react";

import { useChannelGroups } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroups";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { uiHref } from "@/utils/uiHref";

import { formatMultiplier } from "./channelGroupPricing";
import { legacyAccessGroups, toggleChannelGroup } from "./channelGroupSelection";

const CHANNEL_GROUPS_ROUTE = "channel-groups";

interface ChannelGroupPickerProps {
  readonly id?: string;
  readonly value: readonly string[] | undefined;
  readonly onChange: (accessGroups: string[]) => void;
  readonly ariaDescribedBy?: string;
}

const Note = ({ children }: { children: React.ReactNode }) => (
  <p className="text-sm text-muted-foreground">{children}</p>
);

export const ChannelGroupBadges = ({ accessGroups }: { readonly accessGroups: readonly string[] | undefined }) => {
  const groups = useChannelGroups();
  if (accessGroups === undefined || accessGroups.length === 0) return <>No groups assigned</>;
  const names = new Map((groups.data ?? []).map((group) => [group.group_id, group.display_name]));
  return (
    <div className="flex flex-wrap gap-1">
      {accessGroups.map((group) => (
        <Badge key={group} variant="secondary">
          {names.get(group) ?? group}
        </Badge>
      ))}
    </div>
  );
};

export const ChannelGroupPicker = ({ id, value, onChange, ariaDescribedBy }: ChannelGroupPickerProps) => {
  const groups = useChannelGroups();
  const accessGroups = value ?? [];

  if (groups.isPending && groups.fetchStatus === "idle") {
    return <Note>Only proxy admins can change channel groups.</Note>;
  }
  if (groups.isPending) return <Note>Loading groups...</Note>;
  if (groups.isError) return <Note>Could not load channel groups.</Note>;
  if (groups.data.length === 0) {
    return (
      <Note>
        No groups yet.{" "}
        <a className="text-primary hover:underline" href={uiHref(CHANNEL_GROUPS_ROUTE)}>
          Create one on the Channel Groups page
        </a>
      </Note>
    );
  }

  const legacy = legacyAccessGroups(accessGroups, new Set(groups.data.map((group) => group.group_id)));

  return (
    <div id={id} role="group" aria-describedby={ariaDescribedBy} className="flex flex-col gap-2">
      <div className="grid gap-2 sm:grid-cols-2">
        {groups.data.map((group) => (
          <label
            key={group.group_id}
            className="flex cursor-pointer items-start gap-3 rounded-md border p-3 has-data-checked:border-primary has-data-checked:bg-primary/5"
          >
            <Checkbox
              className="mt-0.5"
              checked={accessGroups.includes(group.group_id)}
              onCheckedChange={(checked) => onChange(toggleChannelGroup(accessGroups, group.group_id, checked))}
            />
            <span className="flex min-w-0 flex-col gap-0.5">
              <span className="flex items-center gap-2 text-sm font-medium text-foreground">
                {group.display_name}
                {group.is_builtin && <Badge variant="secondary">Built-in</Badge>}
              </span>
              <span className="text-xs text-muted-foreground">
                <span className="font-mono">{group.group_id}</span> · price {formatMultiplier(group.price_ratio)}
              </span>
            </span>
          </label>
        ))}
      </div>
      {legacy.length > 0 && <Note>Other access groups on this model are kept: {legacy.join(", ")}</Note>}
    </div>
  );
};
