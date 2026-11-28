"use client";

import { Pencil } from "lucide-react";
import React from "react";

import type { ModelTierUsage, TierMetricUsage } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cva.config";

import {
  TIER_METRIC_LABELS,
  formatLimit,
  formatUtilization,
  utilizationPercent,
  utilizationTone,
} from "./rateLimitDisplay";

const GRID = "grid grid-cols-[minmax(0,2fr)_minmax(0,2fr)_4rem_minmax(0,1fr)] items-center gap-4";

const TONE_CLASSES = {
  ok: "bg-primary",
  warn: "bg-amber-500",
  full: "bg-destructive",
} as const;

const MetricRow = ({ usage }: { usage: TierMetricUsage }) => (
  <div className={cn(GRID, "border-t px-4 py-3 text-sm")}>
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
      {usage.tier_limit !== null && usage.tier_limit !== usage.limit && (
        <span className="block text-xs text-muted-foreground">Tier allows {formatLimit(usage.tier_limit)}</span>
      )}
    </span>
  </div>
);

const ModelBlock = ({ model, onEdit }: { model: ModelTierUsage; onEdit?: (model: ModelTierUsage) => void }) => (
  <div className="rounded-md border">
    <div className="flex items-center gap-2 px-4 py-2.5">
      <span className="font-medium text-foreground">{model.model}</span>
      {model.uses_default_limits && <Badge variant="secondary">Default limits</Badge>}
      {onEdit && (
        <Button
          variant="outline"
          size="sm"
          className="ml-auto"
          aria-label={`Edit limits for ${model.model}`}
          onClick={() => onEdit(model)}
        >
          <Pencil className="size-3.5" />
          Edit
        </Button>
      )}
    </div>
    {model.metrics.map((usage) => (
      <MetricRow key={usage.metric} usage={usage} />
    ))}
  </div>
);

interface RateLimitUsageTableProps {
  models: readonly ModelTierUsage[];
  onEdit?: (model: ModelTierUsage) => void;
}

export const RateLimitUsageTable = ({ models, onEdit }: RateLimitUsageTableProps) => (
  <div className="flex flex-col gap-3">
    <div className={cn(GRID, "px-4 text-xs font-medium text-muted-foreground")}>
      <span>Limit</span>
      <span>Peak utilization (24h)</span>
      <span />
      <span className="text-right">Used / Limit</span>
    </div>
    {models.map((model) => (
      <ModelBlock key={model.model} model={model} onEdit={onEdit} />
    ))}
  </div>
);
