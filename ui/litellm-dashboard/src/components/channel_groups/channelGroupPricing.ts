import type { ChannelGroupCatalogEntry } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroupCatalog";

export const formatMultiplier = (multiplier: number): string =>
  `×${multiplier.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`;

const percentFromList = (multiplier: number): number => Math.round(Math.abs(1 - multiplier) * 1000) / 10;

export const priceNote = (multiplier: number): string => {
  const percent = percentFromList(multiplier);
  if (percent === 0) return "List price";
  return multiplier < 1 ? `${percent}% off list price` : `${percent}% above list price`;
};

export const discountLabel = (multiplier: number): string => {
  const percent = percentFromList(multiplier);
  if (percent === 0) return `No discount (${formatMultiplier(multiplier)})`;
  const change = multiplier < 1 ? `${percent}% off` : `${percent}% surcharge`;
  return `Discount ${formatMultiplier(multiplier)} (${change})`;
};

export interface GroupPrice {
  readonly multiplier: number;
  readonly isLowestOfSeveral: boolean;
}

export const modelGroupPrices = (
  groups: readonly ChannelGroupCatalogEntry[],
  selectedGroupId: string | null,
): ReadonlyMap<string, GroupPrice> => {
  const offers = groups
    .filter((group) => selectedGroupId === null || group.group_id === selectedGroupId)
    .flatMap((group) => group.model_names.map((model) => ({ model, multiplier: group.effective_multiplier })));
  const models = new Set(offers.map((offer) => offer.model));
  return new Map(
    Array.from(models, (model) => {
      const multipliers = offers.filter((offer) => offer.model === model).map((offer) => offer.multiplier);
      return [model, { multiplier: Math.min(...multipliers), isLowestOfSeveral: new Set(multipliers).size > 1 }];
    }),
  );
};

export const groupNamesByModel = (groups: readonly ChannelGroupCatalogEntry[]): ReadonlyMap<string, string[]> => {
  const models = new Set(groups.flatMap((group) => group.model_names));
  return new Map(
    Array.from(models, (model) => [
      model,
      groups.filter((group) => group.model_names.includes(model)).map((group) => group.display_name),
    ]),
  );
};
