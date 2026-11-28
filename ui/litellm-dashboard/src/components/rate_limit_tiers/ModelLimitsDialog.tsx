"use client";

import React, { useState } from "react";

import {
  type ModelTierUsage,
  useSetOrganizationModelLimits,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { toast } from "@/lib/toast";

import { buildModelLimits, editableMetrics, initialLimitInputs } from "./modelLimitsForm";
import { TIER_METRIC_LABELS, formatLimit } from "./rateLimitDisplay";

interface ModelLimitsFormProps {
  organizationId: string;
  model: ModelTierUsage;
  onDone: () => void;
}

const ModelLimitsForm = ({ organizationId, model, onDone }: ModelLimitsFormProps) => {
  const [inputs, setInputs] = useState(() => initialLimitInputs(model));
  const [error, setError] = useState<string | null>(null);
  const save = useSetOrganizationModelLimits();

  const submit = (limits: Parameters<typeof save.mutate>[0]["limits"], message: string) =>
    save.mutate(
      { organizationId, model: model.model, limits },
      {
        onSuccess: () => {
          toast.success(message);
          onDone();
        },
        onError: (saveError) => toast.fromError(saveError),
      },
    );

  const onSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const result = buildModelLimits(inputs, model);
    if (result.kind === "invalid") {
      setError(result.error);
      return;
    }
    setError(null);
    submit(result.limits, "Limits saved");
  };

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      {editableMetrics(model).map(({ metric, tierLimit }) => (
        <div key={metric} className="flex flex-col gap-1.5">
          <Label htmlFor={`limit-${metric}`}>{TIER_METRIC_LABELS[metric]}</Label>
          <Input
            id={`limit-${metric}`}
            inputMode="numeric"
            placeholder={`${formatLimit(tierLimit)} (tier limit)`}
            value={inputs[metric]}
            onChange={(event) => setInputs({ ...inputs, [metric]: event.target.value })}
          />
        </div>
      ))}
      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          disabled={save.isPending}
          onClick={() => submit(null, "Limits reset to the tier")}
        >
          Reset to tier limits
        </Button>
        <Button type="submit" disabled={save.isPending}>
          Save
        </Button>
      </DialogFooter>
    </form>
  );
};

interface ModelLimitsDialogProps {
  organizationId: string;
  model: ModelTierUsage | null;
  onClose: () => void;
}

export const ModelLimitsDialog = ({ organizationId, model, onClose }: ModelLimitsDialogProps) => (
  <Dialog open={model !== null} onOpenChange={(open) => !open && onClose()}>
    <DialogContent className="sm:max-w-md">
      <DialogHeader>
        <DialogTitle>Edit limits for {model?.model}</DialogTitle>
        <DialogDescription>
          Set a lower limit to keep this model&apos;s usage below your tier. Leave a field empty to use the tier limit.
        </DialogDescription>
      </DialogHeader>
      {model !== null && (
        <ModelLimitsForm key={model.model} organizationId={organizationId} model={model} onDone={onClose} />
      )}
    </DialogContent>
  </Dialog>
);
