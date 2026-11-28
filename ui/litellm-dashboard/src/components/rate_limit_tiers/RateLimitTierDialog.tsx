"use client";

import { Plus, Trash2 } from "lucide-react";
import React, { useState } from "react";

import { type RateLimitTier, useSaveRateLimitTier } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "@/lib/toast";

import { TIER_METRICS, TIER_METRIC_SHORT_LABELS, type TierMetric } from "./rateLimitDisplay";
import {
  EMPTY_LIMITS,
  type LimitInputs,
  type TierFormValues,
  buildTierBody,
  emptyTierFormValues,
  tierToFormValues,
} from "./tierForm";

const LimitFields = ({
  idPrefix,
  limits,
  onChange,
}: {
  idPrefix: string;
  limits: LimitInputs;
  onChange: (metric: TierMetric, value: string) => void;
}) => (
  <>
    {TIER_METRICS.map((metric) => (
      <Input
        key={metric}
        aria-label={`${idPrefix} ${TIER_METRIC_SHORT_LABELS[metric]}`}
        inputMode="numeric"
        placeholder="No limit"
        value={limits[metric]}
        onChange={(event) => onChange(metric, event.target.value)}
      />
    ))}
  </>
);

interface RateLimitTierDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  existingTier: RateLimitTier | null;
}

const TierForm = ({ existingTier, onDone }: { existingTier: RateLimitTier | null; onDone: () => void }) => {
  const [values, setValues] = useState<TierFormValues>(
    existingTier === null ? emptyTierFormValues : tierToFormValues(existingTier),
  );
  const [error, setError] = useState<string | null>(null);
  const save = useSaveRateLimitTier();
  const isNew = existingTier === null;

  const setRow = (index: number, update: (row: TierFormValues["rows"][number]) => TierFormValues["rows"][number]) =>
    setValues((current) => ({
      ...current,
      rows: current.rows.map((row, rowIndex) => (rowIndex === index ? update(row) : row)),
    }));

  const onSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const result = buildTierBody(values);
    if (result.kind === "invalid") {
      setError(result.error);
      return;
    }
    setError(null);
    save.mutate(
      { body: result.body, isNew },
      {
        onSuccess: () => {
          toast.success(isNew ? "Tier created" : "Tier updated");
          onDone();
        },
        onError: (saveError) => toast.fromError(saveError),
      },
    );
  };

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="tier-id">Tier ID</Label>
          <Input
            id="tier-id"
            value={values.tierId}
            disabled={!isNew}
            placeholder="tier-1"
            onChange={(event) => setValues({ ...values, tierId: event.target.value })}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="tier-alias">Display name</Label>
          <Input
            id="tier-alias"
            value={values.alias}
            placeholder="Tier 1"
            onChange={(event) => setValues({ ...values, alias: event.target.value })}
          />
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="tier-description">Description</Label>
        <Textarea
          id="tier-description"
          value={values.description}
          onChange={(event) => setValues({ ...values, description: event.target.value })}
        />
      </div>

      <div className="flex flex-col gap-2">
        <Label>Per-model limits (per minute)</Label>
        <div className="grid grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))_2.25rem] gap-2 text-xs font-medium text-muted-foreground">
          <span>Model</span>
          {TIER_METRICS.map((metric) => (
            <span key={metric}>{TIER_METRIC_SHORT_LABELS[metric]}</span>
          ))}
          <span />
        </div>
        {values.rows.map((row, index) => (
          <div key={index} className="grid grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))_2.25rem] gap-2">
            <Input
              aria-label={`Model ${index + 1}`}
              placeholder="claude-opus-5-5"
              value={row.model}
              onChange={(event) => setRow(index, (current) => ({ ...current, model: event.target.value }))}
            />
            <LimitFields
              idPrefix={`Model ${index + 1}`}
              limits={row.limits}
              onChange={(metric, value) =>
                setRow(index, (current) => ({ ...current, limits: { ...current.limits, [metric]: value } }))
              }
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`Remove model ${index + 1}`}
              onClick={() => setValues({ ...values, rows: values.rows.filter((_, rowIndex) => rowIndex !== index) })}
            >
              <Trash2 className="size-4" />
            </Button>
          </div>
        ))}
        <Button
          type="button"
          variant="outline"
          className="w-fit"
          onClick={() => setValues({ ...values, rows: [...values.rows, { model: "", limits: EMPTY_LIMITS }] })}
        >
          <Plus className="size-4" />
          Add model
        </Button>
      </div>

      <div className="flex flex-col gap-2">
        <Label>Default limits for models not listed above</Label>
        <div className="grid grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))_2.25rem] gap-2">
          <span className="self-center text-sm text-muted-foreground">Any other model</span>
          <LimitFields
            idPrefix="Default"
            limits={values.defaults}
            onChange={(metric, value) => setValues({ ...values, defaults: { ...values.defaults, [metric]: value } })}
          />
        </div>
      </div>

      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="submit" disabled={save.isPending}>
          {isNew ? "Create tier" : "Save changes"}
        </Button>
      </DialogFooter>
    </form>
  );
};

export const RateLimitTierDialog = ({ open, onOpenChange, existingTier }: RateLimitTierDialogProps) => (
  <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
      <DialogHeader>
        <DialogTitle>{existingTier === null ? "Create rate limit tier" : `Edit ${existingTier.tier_id}`}</DialogTitle>
      </DialogHeader>
      {open && (
        <TierForm key={existingTier?.tier_id ?? "new"} existingTier={existingTier} onDone={() => onOpenChange(false)} />
      )}
    </DialogContent>
  </Dialog>
);
