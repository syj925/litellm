import { describe, expect, it } from "vitest";

import type { Organization } from "@/components/networking";

import { spendBudgetHint, userOrOrganizationSpendBudget, userSpendBudget } from "./spendBudget";

const organization = (spend: number, maxBudget: number | null): Organization =>
  ({
    organization_id: "org-1",
    spend,
    litellm_budget_table: maxBudget === null ? null : { max_budget: maxBudget },
  }) as unknown as Organization;

describe("userOrOrganizationSpendBudget", () => {
  it("prefers the user's own budget over the organization's", () => {
    expect(spendBudgetHint(userOrOrganizationSpendBudget(50, organization(2.5, 10)))).toBe("of $50.00 budget");
  });

  it.each([null, undefined])("falls back to the organization's spend and budget when the user has %s", (own) => {
    expect(spendBudgetHint(userOrOrganizationSpendBudget(own, organization(2.5, 10)))).toBe(
      "$2.50 of $10.00 organization budget",
    );
  });

  it.each([
    ["no organization", null],
    ["an organization without a budget table", organization(2.5, null)],
  ])("says no budget is set for %s", (_, org) => {
    expect(spendBudgetHint(userOrOrganizationSpendBudget(null, org))).toBe("No budget set");
  });

  it("keeps a zero budget, which the proxy enforces as already spent, instead of treating it as unset", () => {
    expect(spendBudgetHint(userOrOrganizationSpendBudget(0, organization(2.5, 10)))).toBe("of $0.00 budget");
    expect(spendBudgetHint(userOrOrganizationSpendBudget(null, organization(2.5, 0)))).toBe(
      "$2.50 of $0.00 organization budget",
    );
  });
});

describe("userSpendBudget", () => {
  it("reads only the user's budget", () => {
    expect(spendBudgetHint(userSpendBudget(25))).toBe("of $25.00 budget");
    expect(spendBudgetHint(userSpendBudget(null))).toBe("No budget set");
  });
});
