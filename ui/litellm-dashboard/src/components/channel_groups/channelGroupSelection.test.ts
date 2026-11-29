import { describe, expect, it } from "vitest";

import type { ChannelGroupCatalogEntry } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroupCatalog";

import {
  keyNeedsChannelGroup,
  legacyAccessGroups,
  modelsOfferedInGroup,
  toggleChannelGroup,
} from "./channelGroupSelection";

const group = (groupId: string, modelNames: string[]): ChannelGroupCatalogEntry => ({
  group_id: groupId,
  display_name: groupId,
  description: null,
  price_ratio: 1,
  effective_multiplier: 1,
  model_names: modelNames,
});

describe("toggleChannelGroup", () => {
  it("adds a group without touching the deployment's other access groups", () => {
    expect(toggleChannelGroup(["sales-team", "claude-official"], "aws-bedrock", true)).toEqual([
      "sales-team",
      "claude-official",
      "aws-bedrock",
    ]);
  });

  it("removes only the unchecked group and keeps legacy access groups", () => {
    expect(toggleChannelGroup(["sales-team", "claude-official", "aws-bedrock"], "claude-official", false)).toEqual([
      "sales-team",
      "aws-bedrock",
    ]);
  });

  it("does not add a group twice", () => {
    expect(toggleChannelGroup(["aws-bedrock"], "aws-bedrock", true)).toEqual(["aws-bedrock"]);
  });
});

describe("legacyAccessGroups", () => {
  it("returns the access groups that are not channel groups", () => {
    expect(legacyAccessGroups(["sales-team", "aws-bedrock"], new Set(["aws-bedrock", "claude-official"]))).toEqual([
      "sales-team",
    ]);
  });
});

describe("keyNeedsChannelGroup", () => {
  const inUse = [group("aws-bedrock", ["claude-sonnet"]), group("claude-official", [])];

  it("requires a group from a customer once a group has deployments", () => {
    expect(keyNeedsChannelGroup("Internal User", inUse)).toBe(true);
    expect(keyNeedsChannelGroup("org_admin", inUse)).toBe(true);
  });

  it("lets a proxy admin leave a key ungrouped", () => {
    expect(keyNeedsChannelGroup("Admin", inUse)).toBe(false);
    expect(keyNeedsChannelGroup("proxy_admin", inUse)).toBe(false);
  });

  it("does not require a group when no group has deployments yet", () => {
    expect(keyNeedsChannelGroup("Internal User", [group("aws-bedrock", [])])).toBe(false);
  });
});

describe("modelsOfferedInGroup", () => {
  const bedrock = group("aws-bedrock", ["claude-sonnet", "claude-haiku"]);

  it("keeps only the models the group offers", () => {
    expect(modelsOfferedInGroup(["claude-sonnet", "gpt-5", "claude-haiku"], bedrock)).toEqual([
      "claude-sonnet",
      "claude-haiku",
    ]);
  });

  it("keeps the all-models choices, which the group narrows server side", () => {
    expect(modelsOfferedInGroup(["all-team-models", "gpt-5"], bedrock)).toEqual(["all-team-models"]);
  });

  it("returns every model when no group is chosen", () => {
    expect(modelsOfferedInGroup(["claude-sonnet", "gpt-5"], undefined)).toEqual(["claude-sonnet", "gpt-5"]);
  });
});
