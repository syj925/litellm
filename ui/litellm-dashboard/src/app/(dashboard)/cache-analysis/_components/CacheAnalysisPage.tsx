"use client";

import React from "react";

import CacheLeakageCard from "@/app/(dashboard)/components/costs/CacheLeakageCard";
import { useDailyActivityRange } from "@/app/(dashboard)/components/costs/useDailyActivityRange";
import { pct, usd } from "@/app/(dashboard)/cost-optimization/_components/costOptimizationUtils";
import { Alert, AlertDescription } from "@/components/shared/Alert";
import AdvancedDatePicker from "@/components/shared/advanced_date_picker";
import { Meter, MeterIndicator, MeterTrack } from "@/components/shared/Meter";
import { Page, PageContent } from "@/components/shared/Page";
import { PageHeader, PageHeaderControls, PageHeaderDescription, PageHeaderTitle } from "@/components/shared/PageHeader";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatNumberWithCommas } from "@/utils/dataUtils";

import { cacheAnalysisStats } from "./cacheAnalysisStats";

const DEFAULT_WINDOW_DAYS = 7;

interface CacheAnalysisPageProps {
  accessToken: string | null;
  userId: string | null;
  userRole: string;
}

const StatCard = ({
  label,
  value,
  loading,
  children,
}: {
  label: string;
  value: string;
  loading: boolean;
  children?: React.ReactNode;
}) => (
  <Card size="sm" role="group" aria-label={label}>
    <CardContent className="flex flex-col gap-2">
      <p className="text-sm text-muted-foreground">{label}</p>
      {loading ? <Skeleton className="h-8 w-24" /> : <p className="text-2xl font-semibold tabular-nums">{value}</p>}
      {!loading && children}
    </CardContent>
  </Card>
);

export const CacheAnalysisPage = ({ accessToken, userId, userRole }: CacheAnalysisPageProps) => {
  const activity = useDailyActivityRange(accessToken, userId, userRole, DEFAULT_WINDOW_DAYS);
  const { cachedInputTokens, cachedShare, estimatedSavings } = cacheAnalysisStats(activity.metadata);

  return (
    <Page>
      <PageHeader>
        <PageHeaderTitle>Cache analysis</PageHeaderTitle>
        <PageHeaderDescription>
          How much of your input is served from the prompt cache, and which keys and models are missing it
        </PageHeaderDescription>
        <PageHeaderControls>
          <AdvancedDatePicker value={activity.dateValue} onValueChange={activity.onDateChange} />
        </PageHeaderControls>
      </PageHeader>
      <PageContent>
        {activity.failed && (
          <Alert variant="error">
            <AlertDescription className="text-inherit">
              Fetching cache usage failed, so the numbers below may be empty rather than final. Reload the page to try
              again.
            </AlertDescription>
          </Alert>
        )}
        <div className="grid gap-4 sm:grid-cols-3">
          <StatCard
            label="Cached input tokens"
            value={formatNumberWithCommas(cachedInputTokens)}
            loading={activity.loading}
          />
          <StatCard
            label="Input served from cache"
            value={cachedShare === null ? "—" : pct(cachedShare)}
            loading={activity.loading}
          >
            {cachedShare !== null && (
              <Meter value={cachedShare * 100} aria-label="Input served from cache">
                <MeterTrack>
                  <MeterIndicator />
                </MeterTrack>
              </Meter>
            )}
          </StatCard>
          <StatCard label="Estimated cache savings" value={usd(estimatedSavings)} loading={activity.loading} />
        </div>
        <CacheLeakageCard activity={activity} />
      </PageContent>
    </Page>
  );
};
