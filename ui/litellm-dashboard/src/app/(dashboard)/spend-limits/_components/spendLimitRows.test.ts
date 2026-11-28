import { describe, expect, it } from "vitest";

import {
  type BudgetSource,
  buildSpendLimitRows,
  describeResetPeriod,
  keyBudgetSources,
  parseOrganizationBudgetSources,
} from "./spendLimitRows";

const source = (overrides: Partial<BudgetSource>): BudgetSource => ({
  id: "id",
  name: "name",
  spend: 0,
  maxBudget: null,
  budgetDuration: null,
  budgetResetAt: null,
  ...overrides,
});

describe("buildSpendLimitRows", () => {
  it("marks a budget without a max as having no limit", () => {
    const [row] = buildSpendLimitRows([source({ spend: 12, maxBudget: null })]);

    expect(row.limit).toEqual({ kind: "none" });
    expect(row.spend).toBe(12);
  });

  it("treats missing spend as zero", () => {
    const [row] = buildSpendLimitRows([source({ spend: null, maxBudget: 10 })]);

    expect(row.spend).toBe(0);
    expect(row.limit).toEqual({ kind: "max", maxBudget: 10, percentUsed: 0, tone: "default" });
  });

  it.each([
    [79, 100, 79, "default"],
    [80, 100, 80, "warning"],
    [99.4, 100, 99, "warning"],
    [100, 100, 100, "over"],
    [250, 100, 100, "over"],
    [-5, 100, 0, "default"],
    [0, 0, 100, "over"],
  ])("spend %d of %d shows %d%% used with %s tone", (spend, maxBudget, percentUsed, tone) => {
    const [row] = buildSpendLimitRows([source({ spend, maxBudget })]);

    expect(row.limit).toEqual({ kind: "max", maxBudget, percentUsed, tone });
  });

  it("puts the tightest remaining budget first and unlimited budgets last", () => {
    const rows = buildSpendLimitRows([
      source({ id: "unlimited", name: "a", spend: 1000, maxBudget: null }),
      source({ id: "loose", name: "b", spend: 10, maxBudget: 100 }),
      source({ id: "over", name: "c", spend: 300, maxBudget: 100 }),
      source({ id: "tight", name: "d", spend: 95, maxBudget: 100 }),
      source({ id: "full", name: "e", spend: 100, maxBudget: 100 }),
    ]);

    expect(rows.map((row) => row.id)).toEqual(["over", "full", "tight", "loose", "unlimited"]);
  });

  it("ranks by share used rather than dollars left", () => {
    const rows = buildSpendLimitRows([
      source({ id: "small", name: "a", spend: 5, maxBudget: 10 }),
      source({ id: "big", name: "b", spend: 900, maxBudget: 1000 }),
    ]);

    expect(rows.map((row) => row.id)).toEqual(["big", "small"]);
  });

  it("orders equally tight budgets by name", () => {
    const rows = buildSpendLimitRows([
      source({ id: "2", name: "beta", maxBudget: null }),
      source({ id: "1", name: "alpha", maxBudget: null }),
    ]);

    expect(rows.map((row) => row.name)).toEqual(["alpha", "beta"]);
  });

  it("shows the next reset date only for a budget that resets", () => {
    const [resetting] = buildSpendLimitRows([source({ budgetDuration: "30d", budgetResetAt: "2026-12-01T12:00:00Z" })]);
    const [fixed] = buildSpendLimitRows([source({ budgetDuration: null, budgetResetAt: "2026-12-01T12:00:00Z" })]);

    expect(resetting.resetPeriod).toBe("Resets monthly");
    expect(resetting.nextReset).toBe("Dec 1, 2026");
    expect(fixed.resetPeriod).toBe("Does not reset");
    expect(fixed.nextReset).toBeNull();
  });
});

describe("describeResetPeriod", () => {
  it.each([
    [null, "Does not reset"],
    ["", "Does not reset"],
    ["none", "Does not reset"],
    ["24h", "Resets daily"],
    ["7d", "Resets weekly"],
    ["1mo", "Resets monthly"],
    ["1h", "Resets hourly"],
    ["2w", "Resets every 2 weeks"],
    ["3mo", "Resets every 3 months"],
    ["1m", "Resets every minute"],
    ["45s", "Resets every 45 seconds"],
    ["fortnightly", "Resets every fortnightly"],
  ])("%s -> %s", (duration, expected) => {
    expect(describeResetPeriod(duration)).toBe(expected);
  });
});

describe("keyBudgetSources", () => {
  const key = (token: string, userId: string, keyAlias: string) => ({
    token,
    key_alias: keyAlias,
    key_name: `sk-...${token}`,
    user_id: userId,
    spend: 1,
    max_budget: 5,
    budget_duration: "7d",
    budget_reset_at: "2026-12-01T12:00:00Z",
  });

  it("keeps only the user's own keys and names them by alias, falling back to the masked key", () => {
    const sources = keyBudgetSources(
      [key("a", "me", "prod"), key("b", "teammate", "theirs"), key("c", "me", "")],
      "me",
    );

    expect(sources.map((s) => s.name)).toEqual(["prod", "sk-...c"]);
    expect(sources[0]).toMatchObject({ spend: 1, maxBudget: 5, budgetDuration: "7d" });
  });
});

describe("parseOrganizationBudgetSources", () => {
  it("reads the budget from the organization's budget table and drops member data", () => {
    const sources = parseOrganizationBudgetSources([
      {
        organization_id: "org-1",
        organization_alias: "Research",
        spend: 40,
        litellm_budget_table: { max_budget: 100, budget_duration: "30d", budget_reset_at: "2026-12-01T12:00:00Z" },
        members: [{ user_id: "someone-else", user_email: "someone@example.com" }],
        users: [{ user_id: "someone-else" }],
      },
      { organization_id: "org-2", organization_alias: null, spend: 0, litellm_budget_table: null },
    ]);

    expect(sources).toEqual([
      {
        id: "org-1",
        name: "Research",
        spend: 40,
        maxBudget: 100,
        budgetDuration: "30d",
        budgetResetAt: "2026-12-01T12:00:00Z",
      },
      {
        id: "org-2",
        name: "org-2",
        spend: 0,
        maxBudget: undefined,
        budgetDuration: undefined,
        budgetResetAt: undefined,
      },
    ]);
  });

  it("reports a malformed response instead of guessing", () => {
    expect(parseOrganizationBudgetSources({ organizations: [] })).toBeNull();
    expect(parseOrganizationBudgetSources([{ organization_alias: "no id" }])).toBeNull();
  });
});
