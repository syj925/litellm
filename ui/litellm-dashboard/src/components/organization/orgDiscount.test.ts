import { describe, expect, it } from "vitest";

import { parseDiscountMultiplier } from "./orgDiscount";

describe("parseDiscountMultiplier", () => {
  it.each([
    ["0.9", 0.9],
    [" 1 ", 1],
    ["10", 10],
  ])("accepts %j", (raw, multiplier) => {
    expect(parseDiscountMultiplier(raw)).toEqual({ kind: "valid", multiplier });
  });

  it.each(["0", "-0.5", "10.5", "", "abc", "Infinity"])("rejects %j", (raw) => {
    expect(parseDiscountMultiplier(raw).kind).toBe("invalid");
  });
});
