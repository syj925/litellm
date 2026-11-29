import { describe, expect, it } from "vitest";

import type { ChannelGroupCatalogEntry } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroupCatalog";

import { discountLabel, groupNamesByModel, modelGroupPrices, priceNote } from "./channelGroupPricing";

const group = (groupId: string, effectiveMultiplier: number, modelNames: string[]): ChannelGroupCatalogEntry => ({
  group_id: groupId,
  display_name: `${groupId} name`,
  description: null,
  price_ratio: effectiveMultiplier,
  effective_multiplier: effectiveMultiplier,
  model_names: modelNames,
});

describe("priceNote", () => {
  it.each([
    [1, "List price"],
    [0.9, "10% off list price"],
    [0.875, "12.5% off list price"],
    [1.2, "20% above list price"],
  ])("describes a multiplier of %s as %s", (multiplier, note) => {
    expect(priceNote(multiplier)).toBe(note);
  });
});

describe("discountLabel", () => {
  it.each([
    [0.9, "Discount ×0.90 (10% off)"],
    [1, "No discount (×1.00)"],
    [1.1, "Discount ×1.10 (10% surcharge)"],
  ])("labels %s as %s", (multiplier, label) => {
    expect(discountLabel(multiplier)).toBe(label);
  });
});

describe("modelGroupPrices", () => {
  const groups = [
    group("claude-official", 0.9, ["claude-sonnet", "claude-opus"]),
    group("aws-bedrock", 1.08, ["claude-sonnet", "claude-haiku"]),
  ];

  it("prices every model at its selected group's multiplier and leaves out models the group lacks", () => {
    const prices = modelGroupPrices(groups, "aws-bedrock");

    expect(prices.get("claude-sonnet")).toEqual({ multiplier: 1.08, isLowestOfSeveral: false });
    expect(prices.get("claude-haiku")).toEqual({ multiplier: 1.08, isLowestOfSeveral: false });
    expect(prices.has("claude-opus")).toBe(false);
  });

  it("across all groups, quotes the lowest multiplier and marks it when groups disagree", () => {
    const prices = modelGroupPrices(groups, null);

    expect(prices.get("claude-sonnet")).toEqual({ multiplier: 0.9, isLowestOfSeveral: true });
    expect(prices.get("claude-opus")).toEqual({ multiplier: 0.9, isLowestOfSeveral: false });
    expect(prices.get("claude-haiku")).toEqual({ multiplier: 1.08, isLowestOfSeveral: false });
  });

  it("does not mark a model offered by several groups at the same price", () => {
    const prices = modelGroupPrices([group("a", 1, ["m"]), group("b", 1, ["m"])], null);

    expect(prices.get("m")).toEqual({ multiplier: 1, isLowestOfSeveral: false });
  });
});

describe("groupNamesByModel", () => {
  it("lists the display name of every group that offers a model", () => {
    const names = groupNamesByModel([group("a", 1, ["m", "n"]), group("b", 1, ["m"])]);

    expect(names.get("m")).toEqual(["a name", "b name"]);
    expect(names.get("n")).toEqual(["a name"]);
  });
});
