import { z } from "zod";

import type { ChannelGroup, NewChannelGroupBody } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroups";
import { ApiError } from "@/lib/http/client";

export interface ChannelGroupFormValues {
  readonly groupId: string;
  readonly displayName: string;
  readonly description: string;
  readonly priceRatio: string;
}

export type ChannelGroupFormField = keyof ChannelGroupFormValues;

export type ChannelGroupFormResult =
  | { readonly kind: "valid"; readonly body: NewChannelGroupBody }
  | { readonly kind: "invalid"; readonly field: ChannelGroupFormField; readonly error: string };

const GROUP_ID_PATTERN = /^[a-z0-9][a-z0-9-]{0,62}$/;
const MAX_PRICE_RATIO = 100;
const PriceRatio = z.string().trim().min(1).pipe(z.coerce.number<string>().gt(0).lte(MAX_PRICE_RATIO));

export const emptyChannelGroupForm: ChannelGroupFormValues = {
  groupId: "",
  displayName: "",
  description: "",
  priceRatio: "1",
};

export const channelGroupToFormValues = (group: ChannelGroup): ChannelGroupFormValues => ({
  groupId: group.group_id,
  displayName: group.display_name,
  description: group.description ?? "",
  priceRatio: String(group.price_ratio),
});

export const buildChannelGroupBody = (values: ChannelGroupFormValues): ChannelGroupFormResult => {
  const groupId = values.groupId.trim();
  if (!GROUP_ID_PATTERN.test(groupId)) {
    return {
      kind: "invalid",
      field: "groupId",
      error: "Use lowercase letters, digits and '-', starting with a letter or digit (63 characters at most)",
    };
  }
  const displayName = values.displayName.trim();
  if (displayName === "") {
    return { kind: "invalid", field: "displayName", error: "Enter a display name" };
  }
  const priceRatio = PriceRatio.safeParse(values.priceRatio);
  if (!priceRatio.success) {
    return {
      kind: "invalid",
      field: "priceRatio",
      error: `Price ratio must be greater than 0 and at most ${MAX_PRICE_RATIO}`,
    };
  }
  const description = values.description.trim();
  return {
    kind: "valid",
    body: {
      group_id: groupId,
      display_name: displayName,
      description: description === "" ? null : description,
      price_ratio: priceRatio.data,
    },
  };
};

const InUseDetail = z.object({
  detail: z.object({ key_count: z.number().int().nonnegative(), deployment_count: z.number().int().nonnegative() }),
});

const counted = (count: number, noun: string): string => `${count} ${noun}${count === 1 ? "" : "s"}`;

const usageSummary = (keyCount: number, deploymentCount: number): string =>
  [
    ...(keyCount > 0 ? [counted(keyCount, "key")] : []),
    ...(deploymentCount > 0 ? [counted(deploymentCount, "deployment")] : []),
  ].join(" and ");

const fallbackMessage = (error: unknown): string =>
  error instanceof Error && error.message ? error.message : "Something went wrong. Try again";

export const deleteChannelGroupErrorMessage = (error: unknown, displayName: string): string => {
  if (!(error instanceof ApiError)) return fallbackMessage(error);
  switch (error.status) {
    case 400:
      return `${displayName} is a built-in group and can't be deleted`;
    case 404:
      return `${displayName} no longer exists. Refresh the page to see the current groups`;
    case 409: {
      const parsed = InUseDetail.safeParse(error.body);
      if (!parsed.success)
        return `${displayName} is still in use. Move its keys and deployments to another group first`;
      const { key_count, deployment_count } = parsed.data.detail;
      return `${displayName} is still used by ${usageSummary(key_count, deployment_count)}. Move them to another group first`;
    }
    default:
      return fallbackMessage(error);
  }
};

export const saveChannelGroupErrorMessage = (error: unknown, groupId: string): string => {
  if (!(error instanceof ApiError)) return fallbackMessage(error);
  switch (error.status) {
    case 409:
      return `A group with ID ${groupId} already exists`;
    case 404:
      return `Group ${groupId} no longer exists. Refresh the page to see the current groups`;
    default:
      return fallbackMessage(error);
  }
};
