"use client";

import React from "react";

import type { ChannelGroupCatalogEntry } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroupCatalog";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";

import { formatMultiplier, priceNote } from "./channelGroupPricing";

const NO_GROUP = "__no_channel_group__";

interface ChannelGroupCardsProps {
  readonly id?: string;
  readonly groups: readonly ChannelGroupCatalogEntry[];
  readonly value: string | null | undefined;
  readonly onChange: (groupId: string | null) => void;
  readonly allowNoGroup: boolean;
  readonly ariaInvalid?: boolean;
  readonly ariaDescribedBy?: string;
}

const CARD_CLASS =
  "flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors hover:bg-muted/50 has-data-checked:border-primary has-data-checked:bg-primary/5 has-data-disabled:cursor-not-allowed has-data-disabled:opacity-60";

const modelCount = (count: number): string => (count === 1 ? "1 model" : `${count} models`);

export const ChannelGroupCards = ({
  id,
  groups,
  value,
  onChange,
  allowNoGroup,
  ariaInvalid,
  ariaDescribedBy,
}: ChannelGroupCardsProps) => (
  <RadioGroup
    id={id}
    aria-invalid={ariaInvalid}
    aria-describedby={ariaDescribedBy}
    className="grid gap-3 sm:grid-cols-2"
    value={value ?? NO_GROUP}
    onValueChange={(next: unknown) => onChange(next === NO_GROUP ? null : String(next))}
  >
    {groups.map((group) => (
      <label key={group.group_id} className={CARD_CLASS}>
        <RadioGroupItem value={group.group_id} disabled={group.model_names.length === 0} className="mt-0.5" />
        <span className="flex min-w-0 flex-1 flex-col gap-1">
          <span className="flex items-baseline justify-between gap-2">
            <span className="text-sm font-medium text-foreground">{group.display_name}</span>
            <span className="text-xs font-medium tabular-nums text-foreground">
              {formatMultiplier(group.effective_multiplier)}
            </span>
          </span>
          {group.description && <span className="text-xs text-muted-foreground">{group.description}</span>}
          <span className="text-xs text-muted-foreground">
            {priceNote(group.effective_multiplier)} · {modelCount(group.model_names.length)}
          </span>
        </span>
      </label>
    ))}
    {allowNoGroup && (
      <label className={CARD_CLASS}>
        <RadioGroupItem value={NO_GROUP} className="mt-0.5" />
        <span className="flex min-w-0 flex-col gap-1">
          <span className="text-sm font-medium text-foreground">No group</span>
          <span className="text-xs text-muted-foreground">Routes to any deployment</span>
        </span>
      </label>
    )}
  </RadioGroup>
);
