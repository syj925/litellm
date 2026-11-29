import { z } from "zod";

const MAX_DISCOUNT_MULTIPLIER = 10;
const DiscountMultiplier = z.string().trim().min(1).pipe(z.coerce.number<string>().gt(0).lte(MAX_DISCOUNT_MULTIPLIER));

export type DiscountInput =
  | { readonly kind: "valid"; readonly multiplier: number }
  | { readonly kind: "invalid"; readonly error: string };

export const parseDiscountMultiplier = (raw: string): DiscountInput => {
  const parsed = DiscountMultiplier.safeParse(raw);
  if (!parsed.success) {
    return {
      kind: "invalid",
      error: `Enter a multiplier greater than 0 and at most ${MAX_DISCOUNT_MULTIPLIER}, for example 0.9 for 10% off`,
    };
  }
  return { kind: "valid", multiplier: parsed.data };
};
