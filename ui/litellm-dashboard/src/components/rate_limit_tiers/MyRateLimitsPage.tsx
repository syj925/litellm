"use client";

import { Search } from "lucide-react";
import React, { useState } from "react";

import {
  type CallerOrganization,
  type ModelTierUsage,
  type OrganizationTierUsage,
  useMyRateLimitOrganizations,
  useOrganizationTierUsage,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import { Page, PageContent } from "@/components/shared/Page";
import { PageHeader, PageHeaderDescription, PageHeaderTitle } from "@/components/shared/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";

import { ModelLimitsDialog } from "./ModelLimitsDialog";
import { RateLimitUsageTable } from "./RateLimitUsageTable";
import { matchesModelSearch, tierProgress } from "./tierProgress";

const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

const TierProgressCard = ({ usage }: { usage: OrganizationTierUsage }) => {
  const progress = tierProgress(usage);
  if (progress === null) return null;
  return (
    <div className="flex flex-col gap-2 rounded-md border px-4 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
        <span className="text-foreground">
          {currency.format(usage.lifetime_spend)} spent so far.{" "}
          <span className="text-muted-foreground">
            {currency.format(progress.remaining)} more moves you to {progress.nextTierName}.
          </span>
        </span>
        <span className="text-xs text-muted-foreground">{currency.format(progress.threshold)}</span>
      </div>
      <div
        className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
        role="meter"
        aria-label={`Progress to ${progress.nextTierName}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={progress.percent}
      >
        <div className="h-full rounded-full bg-primary" style={{ width: `${progress.percent}%` }} />
      </div>
    </div>
  );
};

const OrganizationLimits = ({ organizationId }: { organizationId: string }) => {
  const usage = useOrganizationTierUsage(organizationId);
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<ModelTierUsage | null>(null);

  if (usage.isPending) return <Skeleton className="h-64 w-full" />;
  if (usage.isError) return <p className="text-sm text-destructive">Could not load your rate limits.</p>;
  if (usage.data.tier === null) {
    return (
      <p className="text-sm text-muted-foreground">
        Your organization is not on a rate-limit tier yet, so no tier limits apply.
      </p>
    );
  }
  const models = usage.data.models.filter((model) => matchesModelSearch(model, search));
  return (
    <div className="flex flex-col gap-4">
      <TierProgressCard usage={usage.data} />
      <div className="relative w-full max-w-xs">
        <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          aria-label="Search limits"
          placeholder="Search limits"
          className="pl-8"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
      {models.length === 0 ? (
        <p className="text-sm text-muted-foreground">No limits match your search.</p>
      ) : (
        <RateLimitUsageTable models={models} onEdit={usage.data.can_edit_limits ? setEditing : undefined} />
      )}
      <ModelLimitsDialog organizationId={organizationId} model={editing} onClose={() => setEditing(null)} />
    </div>
  );
};

const TierBadge = ({ organizationId }: { organizationId: string }) => {
  const tier = useOrganizationTierUsage(organizationId).data?.tier;
  return tier ? <Badge variant="secondary">{tier.tier_alias || tier.tier_id}</Badge> : null;
};

const OrganizationPicker = ({
  organizations,
  value,
  onChange,
}: {
  organizations: readonly CallerOrganization[];
  value: string;
  onChange: (organizationId: string) => void;
}) => {
  const items = organizations.map((org) => ({
    value: org.organization_id,
    label: org.organization_alias || org.organization_id,
  }));
  return (
    <Select items={items} value={value} onValueChange={(next) => next !== null && onChange(next)}>
      <SelectTrigger className="w-56" aria-label="Organization">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {items.map((item) => (
          <SelectItem key={item.value} value={item.value}>
            {item.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
};

export const MyRateLimitsPage = () => {
  const organizations = useMyRateLimitOrganizations();
  const [picked, setPicked] = useState<string | null>(null);
  const list = organizations.data ?? [];
  const organizationId = picked ?? list[0]?.organization_id ?? null;

  return (
    <Page className="h-full">
      <PageHeader>
        <PageHeaderTitle>
          Rate limits
          {organizationId !== null && <TierBadge organizationId={organizationId} />}
        </PageHeaderTitle>
        <PageHeaderDescription>
          Your rate limits and their peak usage over the last 24 hours. Limits depend on your organization&apos;s tier
          and vary by model.
        </PageHeaderDescription>
      </PageHeader>
      <PageContent className="flex max-w-5xl flex-col gap-4">
        {list.length > 1 && organizationId !== null && (
          <OrganizationPicker organizations={list} value={organizationId} onChange={setPicked} />
        )}
        {organizations.isPending && <Skeleton className="h-64 w-full" />}
        {!organizations.isPending && organizationId === null && (
          <p className="text-sm text-muted-foreground">You are not part of an organization, so no tier limits apply.</p>
        )}
        {organizationId !== null && <OrganizationLimits key={organizationId} organizationId={organizationId} />}
      </PageContent>
    </Page>
  );
};
