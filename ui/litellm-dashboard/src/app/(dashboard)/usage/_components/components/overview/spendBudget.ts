import { sessionOrganization } from "@/app/(dashboard)/hooks/organizations/sessionOrganization";
import type { Organization } from "@/components/networking";

import { formatUsd } from "./overviewData";

export type SpendBudget =
  | Readonly<{ kind: "none" }>
  | Readonly<{ kind: "user"; maxBudget: number }>
  | Readonly<{ kind: "organization"; spend: number; maxBudget: number }>;

export const NO_BUDGET: SpendBudget = { kind: "none" };

export const userSpendBudget = (maxBudget: number | null | undefined): SpendBudget =>
  maxBudget === null || maxBudget === undefined ? NO_BUDGET : { kind: "user", maxBudget };

const organizationSpendBudget = (organization: Organization | null): SpendBudget => {
  const maxBudget: unknown = organization?.litellm_budget_table?.max_budget;
  return organization !== null && typeof maxBudget === "number"
    ? { kind: "organization", spend: organization.spend ?? 0, maxBudget }
    : NO_BUDGET;
};

export const userOrOrganizationSpendBudget = (
  userMaxBudget: number | null | undefined,
  organization: Organization | null,
): SpendBudget => {
  const own = userSpendBudget(userMaxBudget);
  return own.kind === "none" ? organizationSpendBudget(organization) : own;
};

export const sessionSpendBudget = (
  hasProxyWideSpendView: boolean,
  userMaxBudget: number | null | undefined,
  organizations: readonly Organization[] | undefined,
): SpendBudget =>
  hasProxyWideSpendView
    ? userSpendBudget(userMaxBudget)
    : userOrOrganizationSpendBudget(userMaxBudget, sessionOrganization(organizations));

export const spendBudgetHint = (budget: SpendBudget): string => {
  switch (budget.kind) {
    case "none":
      return "No budget set";
    case "user":
      return `of ${formatUsd(budget.maxBudget)} budget`;
    case "organization":
      return `${formatUsd(budget.spend)} of ${formatUsd(budget.maxBudget)} organization budget`;
  }
};
