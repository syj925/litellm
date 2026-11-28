"use client";

import React from "react";

import {
  type ModelTierUsage,
  type TierMetricUsage,
  useAssignRateLimitTier,
  useOrganizationTierUsage,
  useRateLimitTiers,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/cva.config";

import {
  TIER_METRIC_LABELS,
  formatLimit,
  formatUtilization,
  utilizationPercent,
  utilizationTone,
} from "./rateLimitDisplay";

const NO_TIER = "__no_tier__";

const TONE_CLASSES = {
  ok: "bg-primary",
  warn: "bg-amber-500",
  full: "bg-destructive",
} as const;

const MetricRow = ({ usage }: { usage: TierMetricUsage }) => (
  <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,2fr)_4rem_minmax(0,1fr)] items-center gap-4 border-t px-4 py-3 text-sm">
    <span className="text-muted-foreground">{TIER_METRIC_LABELS[usage.metric]}</span>
    <div
      className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
      role="meter"
      aria-label={`${TIER_METRIC_LABELS[usage.metric]} peak utilization`}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={utilizationPercent(usage.peak_utilization_bps)}
    >
      <div
        className={cn("h-full rounded-full", TONE_CLASSES[utilizationTone(usage.peak_utilization_bps)])}
        style={{ width: `${utilizationPercent(usage.peak_utilization_bps)}%` }}
      />
    </div>
    <span className="tabular-nums text-muted-foreground">{formatUtilization(usage.peak_utilization_bps)}</span>
    <span className="text-right tabular-nums">
      <span className="font-medium text-foreground">{formatLimit(usage.peak_used)}</span>
      <span className="text-muted-foreground"> / {formatLimit(usage.limit)}</span>
    </span>
  </div>
);

const ModelBlock = ({ model }: { model: ModelTierUsage }) => (
  <div className="rounded-md border">
    <div className="flex items-center gap-2 px-4 py-3">
      <span className="font-medium text-foreground">{model.model}</span>
      {model.uses_default_limits && <Badge variant="secondary">Default limits</Badge>}
    </div>
    {model.metrics.map((usage) => (
      <MetricRow key={usage.metric} usage={usage} />
    ))}
  </div>
);

interface TierSelectorProps {
  organizationId: string;
  currentTierId: string | null;
}

const TierSelector = ({ organizationId, currentTierId }: TierSelectorProps) => {
  const tiers = useRateLimitTiers();
  const assign = useAssignRateLimitTier();
  const items = [
    { value: NO_TIER, label: "No tier" },
    ...(tiers.data ?? []).map((tier) => ({ value: tier.tier_id, label: tier.tier_alias || tier.tier_id })),
  ];

  const onChange = (value: string | null) => {
    const tierId = value === null || value === NO_TIER ? null : value;
    assign.mutate(
      { organizationId, tierId },
      {
        onSuccess: () => toast.success(tierId === null ? "Tier removed" : "Tier assigned"),
        onError: (error) => toast.fromError(error),
      },
    );
  };

  return (
    <Select items={items} value={currentTierId ?? NO_TIER} onValueChange={onChange} disabled={assign.isPending}>
      <SelectTrigger className="w-56" aria-label="Rate limit tier">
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

const UsageBody = ({ usage }: { usage: ReturnType<typeof useOrganizationTierUsage> }) => {
  if (usage.isPending) return <Skeleton className="h-40 w-full" />;
  if (usage.isError) return <p className="text-sm text-destructive">Could not load rate limits.</p>;
  const { tier, models } = usage.data;
  if (tier === null) {
    return (
      <p className="text-sm text-muted-foreground">
        This organization is not on a rate-limit tier, so no tier limits apply.
      </p>
    );
  }
  if (models.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        The {tier.tier_alias || tier.tier_id} tier does not list any models yet.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,2fr)_4rem_minmax(0,1fr)] gap-4 px-4 text-xs font-medium text-muted-foreground">
        <span>Limit</span>
        <span>Peak utilization (24h)</span>
        <span />
        <span className="text-right">Used at peak / Limit</span>
      </div>
      {models.map((model) => (
        <ModelBlock key={model.model} model={model} />
      ))}
    </div>
  );
};

interface OrgRateLimitsPanelProps {
  organizationId: string;
  canAssignTier: boolean;
}

export const OrgRateLimitsPanel = ({ organizationId, canAssignTier }: OrgRateLimitsPanelProps) => {
  const usage = useOrganizationTierUsage(organizationId);
  const tier = usage.data?.tier ?? null;

  return (
    <Card>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-foreground">Rate limits</h2>
            <p className="text-sm text-muted-foreground">
              Per-model limits from this organization&apos;s tier, shared by every key in the organization. Peak
              utilization is the busiest minute in the last 24 hours.
            </p>
          </div>
          {canAssignTier ? (
            <TierSelector organizationId={organizationId} currentTierId={tier?.tier_id ?? null} />
          ) : (
            tier !== null && <Badge variant="outline">{tier.tier_alias || tier.tier_id}</Badge>
          )}
        </div>

        <UsageBody usage={usage} />
      </CardContent>
    </Card>
  );
};
