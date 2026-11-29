"use client";

import type { ReactNode } from "react";

import {
  useMyRateLimitOrganizations,
  useOrganizationTierUsage,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import { useCurrentUser } from "@/app/(dashboard)/hooks/users/useCurrentUser";
import { useOrganizations } from "@/app/(dashboard)/hooks/organizations/useOrganizations";
import { useDailyActivityRange } from "@/app/(dashboard)/components/costs/useDailyActivityRange";
import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import {
  type OverviewTotals,
  overviewTotals,
} from "@/app/(dashboard)/usage/_components/components/overview/overviewData";
import { sessionSpendBudget } from "@/app/(dashboard)/usage/_components/components/overview/spendBudget";
import { Meter, MeterIndicator, MeterTrack } from "@/components/shared/Meter";
import { OverviewLinkCard } from "@/components/shared/OverviewLinkCard";
import { Page, PageContent } from "@/components/shared/Page";
import { PageHeader, PageHeaderDescription, PageHeaderTitle } from "@/components/shared/PageHeader";
import { Skeleton } from "@/components/ui/skeleton";
import { isAdminRole } from "@/utils/roles";

import {
  type CardSummary,
  type CostSummary,
  cacheSummary,
  costSummary,
  rateLimitSummary,
  usageSummary,
} from "./spendOverviewCards";

type CardState<T extends CardSummary> =
  | Readonly<{ kind: "loading" }>
  | Readonly<{ kind: "error" }>
  | Readonly<{ kind: "ready"; summary: T }>;

const LOADING = { kind: "loading" } as const;
const ERROR = { kind: "error" } as const;

const OverviewCard = <T extends CardSummary>({
  title,
  route,
  state,
  children,
}: {
  title: string;
  route: string;
  state: CardState<T>;
  children?: (summary: T) => ReactNode;
}) => {
  switch (state.kind) {
    case "loading":
      return <OverviewLinkCard title={title} route={route} value={<Skeleton className="h-8 w-24" />} />;
    case "error":
      return <OverviewLinkCard title={title} route={route} value="Unavailable" hint="Could not load this summary" />;
    case "ready":
      return (
        <OverviewLinkCard title={title} route={route} value={state.summary.value} hint={state.summary.hint}>
          {children?.(state.summary)}
        </OverviewLinkCard>
      );
  }
};

const BudgetMeter = ({ summary }: { summary: CostSummary }) =>
  summary.meter === null ? null : (
    <Meter value={summary.meter.percentUsed} aria-label="Budget used">
      <MeterTrack>
        <MeterIndicator tone={summary.meter.tone} />
      </MeterTrack>
    </Meter>
  );

const useCostCard = (isAdmin: boolean): CardState<CostSummary> => {
  const user = useCurrentUser();
  const organizations = useOrganizations();
  if (user.isPending || (!isAdmin && organizations.isPending)) return LOADING;
  if (user.isError || (!isAdmin && organizations.isError)) return ERROR;
  const budget = sessionSpendBudget(isAdmin, user.data.max_budget, organizations.data);
  return { kind: "ready", summary: costSummary(user.data, budget) };
};

const useRateLimitCard = (): CardState<CardSummary> => {
  const organizations = useMyRateLimitOrganizations();
  const organizationId = organizations.data?.[0]?.organization_id ?? null;
  const usage = useOrganizationTierUsage(organizationId ?? "");
  if (organizations.isPending) return LOADING;
  if (organizations.isError) return ERROR;
  if (organizationId === null) return { kind: "ready", summary: rateLimitSummary(null) };
  if (usage.isPending) return LOADING;
  if (usage.isError) return ERROR;
  return { kind: "ready", summary: rateLimitSummary(usage.data) };
};

const USAGE_WINDOW_DAYS = 7;

export const SpendOverview = () => {
  const { accessToken, userId, userRole } = useAuthorized();
  const cost = useCostCard(isAdminRole(userRole ?? ""));
  const rateLimits = useRateLimitCard();
  const activity = useDailyActivityRange(accessToken, userId ?? null, userRole ?? "", USAGE_WINDOW_DAYS);
  const usageState = (summarize: (totals: OverviewTotals) => CardSummary): CardState<CardSummary> => {
    if (activity.loading) return LOADING;
    if (activity.failed) return ERROR;
    return { kind: "ready", summary: summarize(overviewTotals(activity.metadata, null)) };
  };

  return (
    <Page>
      <PageHeader>
        <PageHeaderTitle>Spend & usage</PageHeaderTitle>
        <PageHeaderDescription>
          A snapshot of what you have spent, how much you are sending, and the limits that apply to you
        </PageHeaderDescription>
      </PageHeader>
      <PageContent className="max-w-5xl">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <OverviewCard title="Cost this period" route="spend-limits" state={cost}>
            {(summary) => <BudgetMeter summary={summary} />}
          </OverviewCard>
          <OverviewCard
            title={`Usage, last ${USAGE_WINDOW_DAYS} days`}
            route="usage"
            state={usageState(usageSummary)}
          />
          <OverviewCard title="Rate limits" route="rate-limits" state={rateLimits} />
          <OverviewCard title="Cache analysis" route="cache-analysis" state={usageState(cacheSummary)} />
        </div>
      </PageContent>
    </Page>
  );
};
