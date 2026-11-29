"use client";

import type { UseFormReturn } from "react-hook-form";

import {
  type ChannelGroupCatalogEntry,
  useChannelGroupCatalog,
} from "@/app/(dashboard)/hooks/channelGroups/useChannelGroupCatalog";
import { ChannelGroupCards } from "@/components/channel_groups/ChannelGroupCards";
import { keyNeedsChannelGroup, modelsOfferedInGroup } from "@/components/channel_groups/channelGroupSelection";
import { FormField } from "@/components/shared/form/FormField";

import type { KeyEditFormValues } from "./keyEditFormValues";

export interface KeyChannelGroup {
  readonly groups: readonly ChannelGroupCatalogEntry[];
  readonly offeredModels: (models: readonly string[]) => string[];
}

export const useKeyChannelGroup = (selectedGroupId: string | null | undefined): KeyChannelGroup => {
  const groups = useChannelGroupCatalog().data?.groups ?? [];
  const selected = groups.find((group) => group.group_id === selectedGroupId);
  return { groups, offeredModels: (models) => modelsOfferedInGroup(models, selected) };
};

interface KeyChannelGroupFieldProps {
  readonly form: UseFormReturn<KeyEditFormValues>;
  readonly groups: readonly ChannelGroupCatalogEntry[];
  readonly userRole: string | null;
}

export const KeyChannelGroupField = ({ form, groups, userRole }: KeyChannelGroupFieldProps) => {
  if (groups.length === 0) return null;
  const changeGroup = (onChange: (groupId: string | null) => void) => (groupId: string | null) => {
    onChange(groupId);
    const group = groups.find((candidate) => candidate.group_id === groupId);
    form.setValue("models", modelsOfferedInGroup(form.getValues("models") ?? [], group), { shouldDirty: true });
  };
  return (
    <FormField control={form.control} name="channel_group_id" label="Group">
      {({ id, value, onChange }) => (
        <ChannelGroupCards
          id={id}
          groups={groups}
          value={value}
          onChange={changeGroup(onChange)}
          allowNoGroup={!keyNeedsChannelGroup(userRole, groups)}
        />
      )}
    </FormField>
  );
};
