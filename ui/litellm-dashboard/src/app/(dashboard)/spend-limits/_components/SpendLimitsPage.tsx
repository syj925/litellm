"use client";

import type { UseQueryResult } from "@tanstack/react-query";

import { useKeys } from "@/app/(dashboard)/hooks/keys/useKeys";
import { useOrganizations } from "@/app/(dashboard)/hooks/organizations/useOrganizations";
import { useAllTeams } from "@/app/(dashboard)/hooks/teams/useTeams";
import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import { useCurrentUser } from "@/app/(dashboard)/hooks/users/useCurrentUser";
import { Meter, MeterIndicator, MeterTrack } from "@/components/shared/Meter";
import { Page, PageContent } from "@/components/shared/Page";
import { PageHeader, PageHeaderDescription, PageHeaderTitle } from "@/components/shared/PageHeader";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

import {
  type BudgetSource,
  buildSpendLimitRows,
  keyBudgetSources,
  parseOrganizationBudgetSources,
  type SpendLimitRow,
  teamBudgetSources,
  userBudgetSource,
} from "./spendLimitRows";

const KEY_PAGE_SIZE = 100;

const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

type SectionState =
  | Readonly<{ status: "loading" }>
  | Readonly<{ status: "error" }>
  | Readonly<{ status: "ready"; sources: readonly BudgetSource[] }>;

const sectionState = <T,>(
  query: Pick<UseQueryResult<T>, "isPending" | "isError" | "data">,
  toSources: (data: T) => readonly BudgetSource[] | null,
): SectionState => {
  if (query.isError) return { status: "error" };
  if (query.isPending || query.data === undefined) return { status: "loading" };
  const sources = toSources(query.data);
  return sources === null ? { status: "error" } : { status: "ready", sources };
};

const SpendLimitRowView = ({ row }: { row: SpendLimitRow }) => (
  <li className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
    <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
      <span className="font-medium text-foreground">{row.name}</span>
      <span className="tabular-nums">
        <span className="text-foreground">{currency.format(row.spend)}</span>
        <span className="text-muted-foreground">
          {" / "}
          {row.limit.kind === "max" ? currency.format(row.limit.maxBudget) : "No limit"}
        </span>
      </span>
    </div>
    {row.limit.kind === "max" && (
      <Meter
        value={row.limit.percentUsed}
        max={100}
        aria-label={`${row.name} budget used`}
        aria-valuetext={`${row.limit.percentUsed}% used`}
      >
        <MeterTrack>
          <MeterIndicator tone={row.limit.tone} />
        </MeterTrack>
      </Meter>
    )}
    <p className="text-xs text-muted-foreground">
      {row.resetPeriod}
      {row.nextReset !== null && ` · Next reset ${row.nextReset}`}
    </p>
  </li>
);

const SpendLimitSection = ({
  title,
  budgetsName,
  empty,
  state,
  note,
}: {
  title: string;
  budgetsName: string;
  empty: string;
  state: SectionState;
  note?: string;
}) => (
  <Card>
    <CardHeader>
      <CardTitle>{title}</CardTitle>
    </CardHeader>
    <CardContent>
      {state.status === "loading" && <Skeleton className="h-12 w-full" />}
      {state.status === "error" && <p className="text-sm text-destructive">Could not load {budgetsName}.</p>}
      {state.status === "ready" && state.sources.length === 0 && (
        <p className="text-sm text-muted-foreground">{empty}</p>
      )}
      {state.status === "ready" && state.sources.length > 0 && (
        <ul aria-label={budgetsName.charAt(0).toUpperCase() + budgetsName.slice(1)} className="flex flex-col divide-y">
          {buildSpendLimitRows(state.sources).map((row) => (
            <SpendLimitRowView key={row.id} row={row} />
          ))}
        </ul>
      )}
      {note !== undefined && <p className="mt-3 text-xs text-muted-foreground">{note}</p>}
    </CardContent>
  </Card>
);

export const SpendLimitsPage = () => {
  const { userId } = useAuthorized();
  const user = useCurrentUser();
  const organizations = useOrganizations();
  const teams = useAllTeams();
  const keys = useKeys(1, KEY_PAGE_SIZE, { userID: userId, ownKeysOnly: true }, { enabled: userId !== null });
  const keysTruncated = keys.data !== undefined && keys.data.total_count > keys.data.keys.length;

  return (
    <Page className="h-full">
      <PageHeader>
        <PageHeaderTitle>Spend limits</PageHeaderTitle>
        <PageHeaderDescription>
          How much of each budget that applies to you has been spent, and when it resets. Requests are blocked once a
          budget is used up.
        </PageHeaderDescription>
      </PageHeader>
      <PageContent className="flex max-w-5xl flex-col gap-4">
        <SpendLimitSection
          title="You"
          budgetsName="your personal budget"
          empty="No personal budget."
          state={sectionState(user, (data) => [userBudgetSource(data)])}
        />
        <SpendLimitSection
          title="Organization"
          budgetsName="organization budgets"
          empty="You are not part of an organization."
          state={sectionState(organizations, parseOrganizationBudgetSources)}
        />
        <SpendLimitSection
          title="Teams"
          budgetsName="team budgets"
          empty="You are not on any team."
          state={sectionState(teams, teamBudgetSources)}
        />
        <SpendLimitSection
          title="API keys"
          budgetsName="API key budgets"
          empty="You have no API keys."
          state={sectionState(keys, (data) => keyBudgetSources(data.keys, userId ?? ""))}
          note={keysTruncated ? `Showing budgets for the first ${KEY_PAGE_SIZE} keys only.` : undefined}
        />
      </PageContent>
    </Page>
  );
};
