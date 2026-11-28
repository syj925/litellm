import { z } from "zod";

import type { KeyResponse, Team } from "@/components/key_team_helpers/key_list";
import type { UserInfoV2Response } from "@/components/networking";
import { formatBudgetReset } from "@/utils/budgetUtils";

export type MeterTone = "default" | "warning" | "over";

export type BudgetLimit =
  | Readonly<{ kind: "none" }>
  | Readonly<{ kind: "max"; maxBudget: number; percentUsed: number; tone: MeterTone }>;

export type BudgetSource = Readonly<{
  id: string;
  name: string;
  spend: number | null | undefined;
  maxBudget: number | null | undefined;
  budgetDuration: string | null | undefined;
  budgetResetAt: string | null | undefined;
}>;

export type SpendLimitRow = Readonly<{
  id: string;
  name: string;
  spend: number;
  limit: BudgetLimit;
  resetPeriod: string;
  nextReset: string | null;
}>;

const WARNING_PERCENT = 80;
const FULL_PERCENT = 100;

const DURATION_PATTERN = /^(\d+)(mo|[smhdw])$/;

const DURATION_WORDS: Readonly<Record<string, string>> = {
  "1h": "hourly",
  "24h": "daily",
  "1d": "daily",
  "7d": "weekly",
  "1w": "weekly",
  "30d": "monthly",
  "1mo": "monthly",
  hourly: "hourly",
  daily: "daily",
  weekly: "weekly",
  monthly: "monthly",
};

const UNIT_NAMES: Readonly<Record<string, string>> = {
  s: "second",
  m: "minute",
  h: "hour",
  d: "day",
  w: "week",
  mo: "month",
};

export const describeResetPeriod = (budgetDuration: string | null | undefined): string => {
  const duration = budgetDuration?.trim().toLowerCase() ?? "";
  if (duration === "" || duration === "none") return "Does not reset";
  const word = DURATION_WORDS[duration];
  if (word !== undefined) return `Resets ${word}`;
  const match = DURATION_PATTERN.exec(duration);
  if (match === null) return `Resets every ${budgetDuration}`;
  const count = Number(match[1]);
  const unit = UNIT_NAMES[match[2]];
  return count === 1 ? `Resets every ${unit}` : `Resets every ${count} ${unit}s`;
};

const toneFor = (percent: number): MeterTone => {
  if (percent >= FULL_PERCENT) return "over";
  if (percent >= WARNING_PERCENT) return "warning";
  return "default";
};

const usedRatio = (spend: number, maxBudget: number): number =>
  maxBudget > 0 ? spend / maxBudget : Number.POSITIVE_INFINITY;

export const budgetLimit = (spend: number, maxBudget: number | null | undefined): BudgetLimit => {
  if (maxBudget === null || maxBudget === undefined) return { kind: "none" };
  const percentUsed = Math.min(FULL_PERCENT, Math.max(0, Math.round(usedRatio(spend, maxBudget) * 100)));
  return { kind: "max", maxBudget, percentUsed, tone: toneFor(percentUsed) };
};

const toRow = (source: BudgetSource): SpendLimitRow => {
  const spend = source.spend ?? 0;
  return {
    id: source.id,
    name: source.name,
    spend,
    limit: budgetLimit(spend, source.maxBudget),
    resetPeriod: describeResetPeriod(source.budgetDuration),
    nextReset: source.budgetDuration ? formatBudgetReset(source.budgetResetAt) : null,
  };
};

const remainingShare = (row: SpendLimitRow): number =>
  row.limit.kind === "none" ? Number.POSITIVE_INFINITY : 1 - usedRatio(row.spend, row.limit.maxBudget);

const tightestFirst = (a: SpendLimitRow, b: SpendLimitRow): number =>
  remainingShare(a) - remainingShare(b) || a.name.localeCompare(b.name);

export const buildSpendLimitRows = (sources: readonly BudgetSource[]): readonly SpendLimitRow[] =>
  sources.map(toRow).toSorted(tightestFirst);

export const userBudgetSource = (
  user: Pick<
    UserInfoV2Response,
    "user_id" | "user_alias" | "user_email" | "spend" | "max_budget" | "budget_duration" | "budget_reset_at"
  >,
): BudgetSource => ({
  id: user.user_id,
  name: user.user_alias || user.user_email || user.user_id,
  spend: user.spend,
  maxBudget: user.max_budget,
  budgetDuration: user.budget_duration,
  budgetResetAt: user.budget_reset_at,
});

export const teamBudgetSources = (
  teams: readonly Pick<
    Team,
    "team_id" | "team_alias" | "spend" | "max_budget" | "budget_duration" | "budget_reset_at"
  >[],
): readonly BudgetSource[] =>
  teams.map((team) => ({
    id: team.team_id,
    name: team.team_alias || team.team_id,
    spend: team.spend,
    maxBudget: team.max_budget,
    budgetDuration: team.budget_duration,
    budgetResetAt: team.budget_reset_at,
  }));

export const keyBudgetSources = (
  keys: readonly Pick<
    KeyResponse,
    "token" | "key_alias" | "key_name" | "user_id" | "spend" | "max_budget" | "budget_duration" | "budget_reset_at"
  >[],
  userId: string,
): readonly BudgetSource[] =>
  keys
    .filter((key) => key.user_id === userId)
    .map((key) => ({
      id: key.token,
      name: key.key_alias || key.key_name || key.token,
      spend: key.spend,
      maxBudget: key.max_budget,
      budgetDuration: key.budget_duration,
      budgetResetAt: key.budget_reset_at,
    }));

const organizationBudgetSchema = z.object({
  organization_id: z.string(),
  organization_alias: z.string().nullish(),
  spend: z.number().nullish(),
  litellm_budget_table: z
    .object({
      max_budget: z.number().nullish(),
      budget_duration: z.string().nullish(),
      budget_reset_at: z.string().nullish(),
    })
    .nullish(),
});

const organizationBudgetsSchema = z.array(organizationBudgetSchema);

export const parseOrganizationBudgetSources = (data: unknown): readonly BudgetSource[] | null => {
  const parsed = organizationBudgetsSchema.safeParse(data);
  if (!parsed.success) return null;
  return parsed.data.map((org) => ({
    id: org.organization_id,
    name: org.organization_alias || org.organization_id,
    spend: org.spend,
    maxBudget: org.litellm_budget_table?.max_budget,
    budgetDuration: org.litellm_budget_table?.budget_duration,
    budgetResetAt: org.litellm_budget_table?.budget_reset_at,
  }));
};
