"use client";

import React, { useState } from "react";

import { useSetOrganizationDiscount } from "@/app/(dashboard)/hooks/organizations/useOrganizationDiscount";
import { discountLabel } from "@/components/channel_groups/channelGroupPricing";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { toast } from "@/lib/toast";

import { parseDiscountMultiplier } from "./orgDiscount";

interface OrgDiscountCardProps {
  readonly organizationId: string;
  readonly discountMultiplier: number | undefined;
  readonly canEdit: boolean;
}

const DiscountForm = ({
  organizationId,
  current,
  onDone,
}: {
  organizationId: string;
  current: number;
  onDone: () => void;
}) => {
  const [raw, setRaw] = useState(String(current));
  const [error, setError] = useState<string | null>(null);
  const save = useSetOrganizationDiscount();
  const parsed = parseDiscountMultiplier(raw);

  const onSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (parsed.kind === "invalid") {
      setError(parsed.error);
      return;
    }
    setError(null);
    save.mutate(
      { organizationId, discountMultiplier: parsed.multiplier },
      {
        onSuccess: () => {
          toast.success("Discount updated");
          onDone();
        },
        onError: (saveError) => setError(saveError.message),
      },
    );
  };

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <Label htmlFor="org-discount-multiplier">Discount multiplier</Label>
        <Input
          id="org-discount-multiplier"
          inputMode="decimal"
          className="w-40"
          value={raw}
          onChange={(event) => setRaw(event.target.value)}
        />
        <p className="text-xs text-muted-foreground">
          {parsed.kind === "valid" ? discountLabel(parsed.multiplier) : "0.9 means 10% off, 1 means no discount"}
        </p>
      </div>
      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="submit" disabled={save.isPending}>
          Save discount
        </Button>
      </DialogFooter>
    </form>
  );
};

export const OrgDiscountCard = ({ organizationId, discountMultiplier, canEdit }: OrgDiscountCardProps) => {
  const [editing, setEditing] = useState(false);
  const current = discountMultiplier ?? 1;
  return (
    <Card>
      <CardContent>
        <div className="flex items-start justify-between gap-2">
          <p className="text-sm text-muted-foreground">Pricing</p>
          {canEdit && (
            <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
              Edit discount
            </Button>
          )}
        </div>
        <p className="mt-2 text-xl font-semibold text-foreground">{discountLabel(current)}</p>
        <p className="text-sm text-muted-foreground">
          Applied to every key in this organization, on top of its group&apos;s price ratio
        </p>
      </CardContent>
      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Edit organization discount</DialogTitle>
          </DialogHeader>
          {editing && (
            <DiscountForm organizationId={organizationId} current={current} onDone={() => setEditing(false)} />
          )}
        </DialogContent>
      </Dialog>
    </Card>
  );
};
