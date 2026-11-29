"use client";

import type { ChannelGroupCatalogEntry } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroupCatalog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

import { discountLabel } from "./channelGroupPricing";

const ALL_GROUPS = "__all_channel_groups__";

interface ModelHubGroupFilterProps {
  readonly groups: readonly ChannelGroupCatalogEntry[];
  readonly value: string | null;
  readonly onChange: (groupId: string | null) => void;
  readonly customerDiscount: number | null;
}

export const ModelHubGroupFilter = ({ groups, value, onChange, customerDiscount }: ModelHubGroupFilterProps) => {
  const items = [
    { value: ALL_GROUPS, label: "All groups" },
    ...groups.map((group) => ({ value: group.group_id, label: group.display_name })),
  ];
  return (
    <div className="mb-4 flex flex-wrap items-end gap-4">
      <div>
        <p className="mb-2 text-sm font-medium">Group:</p>
        <Select
          items={items}
          value={value ?? ALL_GROUPS}
          onValueChange={(next: string | null) => onChange(next === null || next === ALL_GROUPS ? null : next)}
        >
          <SelectTrigger aria-label="Group" className="w-56">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {items.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {customerDiscount !== null && (
        <p className="pb-2 text-sm text-muted-foreground">
          Your organization: {discountLabel(customerDiscount)}. Prices below include your group and discount.
        </p>
      )}
    </div>
  );
};
