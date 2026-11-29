"use client";

import React, { useState } from "react";

import { type ChannelGroup, useSaveChannelGroup } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroups";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "@/lib/toast";

import {
  type ChannelGroupFormValues,
  buildChannelGroupBody,
  channelGroupToFormValues,
  emptyChannelGroupForm,
  saveChannelGroupErrorMessage,
} from "./channelGroupForm";

interface ChannelGroupDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly existingGroup: ChannelGroup | null;
}

const ChannelGroupForm = ({ existingGroup, onDone }: { existingGroup: ChannelGroup | null; onDone: () => void }) => {
  const [values, setValues] = useState<ChannelGroupFormValues>(
    existingGroup === null ? emptyChannelGroupForm : channelGroupToFormValues(existingGroup),
  );
  const [error, setError] = useState<string | null>(null);
  const save = useSaveChannelGroup();
  const isNew = existingGroup === null;

  const onSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const result = buildChannelGroupBody(values);
    if (result.kind === "invalid") {
      setError(result.error);
      return;
    }
    setError(null);
    save.mutate(isNew ? { kind: "create", body: result.body } : { kind: "update", body: result.body }, {
      onSuccess: () => {
        toast.success(isNew ? "Group created" : "Group updated");
        onDone();
      },
      onError: (saveError) => setError(saveChannelGroupErrorMessage(saveError, result.body.group_id)),
    });
  };

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="channel-group-display-name">Display name</Label>
          <Input
            id="channel-group-display-name"
            value={values.displayName}
            placeholder="AWS Bedrock"
            onChange={(event) => setValues({ ...values, displayName: event.target.value })}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="channel-group-id">Group ID</Label>
          <Input
            id="channel-group-id"
            className="font-mono"
            value={values.groupId}
            disabled={!isNew}
            placeholder="aws-bedrock"
            onChange={(event) => setValues({ ...values, groupId: event.target.value })}
          />
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="channel-group-description">Description</Label>
        <Textarea
          id="channel-group-description"
          value={values.description}
          placeholder="Shown to customers when they pick a group for a key"
          onChange={(event) => setValues({ ...values, description: event.target.value })}
        />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="channel-group-price-ratio">Price ratio</Label>
        <Input
          id="channel-group-price-ratio"
          inputMode="decimal"
          className="w-40"
          value={values.priceRatio}
          onChange={(event) => setValues({ ...values, priceRatio: event.target.value })}
        />
        <p className="text-xs text-muted-foreground">
          Keys in this group pay the list price times this ratio, before the organization&apos;s discount. 1 means list
          price.
        </p>
      </div>
      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button type="submit" disabled={save.isPending}>
          {isNew ? "Create group" : "Save changes"}
        </Button>
      </DialogFooter>
    </form>
  );
};

export const ChannelGroupDialog = ({ open, onOpenChange, existingGroup }: ChannelGroupDialogProps) => (
  <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent className="sm:max-w-xl">
      <DialogHeader>
        <DialogTitle>
          {existingGroup === null ? "Create channel group" : `Edit ${existingGroup.display_name}`}
        </DialogTitle>
      </DialogHeader>
      {open && (
        <ChannelGroupForm
          key={existingGroup?.group_id ?? "new"}
          existingGroup={existingGroup}
          onDone={() => onOpenChange(false)}
        />
      )}
    </DialogContent>
  </Dialog>
);
