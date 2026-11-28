"use client";

import { Layers, Pencil, Plus, Trash2 } from "lucide-react";
import React, { useState } from "react";

import {
  type RateLimitTier,
  useDeleteRateLimitTier,
  useRateLimitTiers,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";
import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import DeleteResourceModal from "@/components/common_components/DeleteResourceModal";
import { Page, PageContent } from "@/components/shared/Page";
import { PageHeader, PageHeaderControls, PageHeaderDescription, PageHeaderTitle } from "@/components/shared/PageHeader";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { toast } from "@/lib/toast";
import { isProxyAdminRole } from "@/utils/roles";

import { RateLimitTierDialog } from "./RateLimitTierDialog";
import { summarizeLimit } from "./rateLimitDisplay";

type DialogState = { readonly kind: "closed" } | { readonly kind: "open"; readonly tier: RateLimitTier | null };

const MessageRow = ({ children }: { children: React.ReactNode }) => (
  <TableRow>
    <TableCell colSpan={5} className="text-muted-foreground">
      {children}
    </TableCell>
  </TableRow>
);

interface TierRowsProps {
  tiers: ReturnType<typeof useRateLimitTiers>;
  canModify: boolean;
  onEdit: (tier: RateLimitTier) => void;
  onDelete: (tier: RateLimitTier) => void;
}

const TierRows = ({ tiers, canModify, onEdit, onDelete }: TierRowsProps) => {
  if (tiers.isPending) return <MessageRow>Loading tiers...</MessageRow>;
  if (tiers.isError) return <MessageRow>Could not load tiers.</MessageRow>;
  if (tiers.data.length === 0) return <MessageRow>No tiers yet</MessageRow>;
  return tiers.data.map((tier) => (
    <TableRow key={tier.tier_id}>
      <TableCell>
        <div className="font-medium text-foreground">{tier.tier_alias || tier.tier_id}</div>
        <div className="font-mono text-xs text-muted-foreground">{tier.tier_id}</div>
        {tier.description && <div className="text-xs text-muted-foreground">{tier.description}</div>}
      </TableCell>
      <TableCell>
        <div className="flex flex-col gap-1 text-sm">
          {Object.entries(tier.model_limits ?? {}).map(([model, limit]) => (
            <span key={model}>
              <span className="font-medium text-foreground">{model}</span>
              <span className="text-muted-foreground">: {summarizeLimit(limit)}</span>
            </span>
          ))}
        </div>
      </TableCell>
      <TableCell className="text-sm text-muted-foreground">{summarizeLimit(tier.default_limits)}</TableCell>
      <TableCell className="text-sm text-muted-foreground">{new Date(tier.updated_at).toLocaleDateString()}</TableCell>
      {canModify && (
        <TableCell>
          <div className="flex gap-1">
            <Button variant="ghost" size="icon" aria-label={`Edit ${tier.tier_id}`} onClick={() => onEdit(tier)}>
              <Pencil className="size-4" />
            </Button>
            <Button variant="ghost" size="icon" aria-label={`Delete ${tier.tier_id}`} onClick={() => onDelete(tier)}>
              <Trash2 className="size-4" />
            </Button>
          </div>
        </TableCell>
      )}
    </TableRow>
  ));
};

export const RateLimitTiersPanel = () => {
  const { userRole } = useAuthorized();
  const canModify = isProxyAdminRole(userRole ?? "");
  const tiers = useRateLimitTiers();
  const deleteTier = useDeleteRateLimitTier();
  const [dialog, setDialog] = useState<DialogState>({ kind: "closed" });
  const [pendingDelete, setPendingDelete] = useState<RateLimitTier | null>(null);

  const confirmDelete = () => {
    if (pendingDelete === null) return;
    deleteTier.mutate(pendingDelete.tier_id, {
      onSuccess: () => toast.success("Tier deleted"),
      onError: (error) => toast.fromError(error),
      onSettled: () => setPendingDelete(null),
    });
  };

  return (
    <Page className="h-full">
      <PageHeader>
        <PageHeaderTitle>
          <Layers />
          Rate Limit Tiers
        </PageHeaderTitle>
        <PageHeaderDescription>
          Per-model request, input-token and output-token limits per minute. Assign a tier to an organization from the
          organization&apos;s Rate Limits tab.
        </PageHeaderDescription>
        <PageHeaderControls>
          {canModify && (
            <Button onClick={() => setDialog({ kind: "open", tier: null })}>
              <Plus className="size-4" />
              Create Tier
            </Button>
          )}
        </PageHeaderControls>
      </PageHeader>
      <PageContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Tier</TableHead>
              <TableHead>Models</TableHead>
              <TableHead>Default limits</TableHead>
              <TableHead>Updated</TableHead>
              {canModify && <TableHead className="w-24" />}
            </TableRow>
          </TableHeader>
          <TableBody>
            <TierRows
              tiers={tiers}
              canModify={canModify}
              onEdit={(tier) => setDialog({ kind: "open", tier })}
              onDelete={setPendingDelete}
            />
          </TableBody>
        </Table>
      </PageContent>
      <RateLimitTierDialog
        open={dialog.kind === "open"}
        onOpenChange={(open) => !open && setDialog({ kind: "closed" })}
        existingTier={dialog.kind === "open" ? dialog.tier : null}
      />
      <DeleteResourceModal
        isOpen={pendingDelete !== null}
        title="Delete tier?"
        message="Organizations on this tier will have no tier limits until they are assigned another tier."
        resourceInformationTitle="Tier"
        resourceInformation={[{ label: "Tier ID", value: pendingDelete?.tier_id, code: true }]}
        onCancel={() => setPendingDelete(null)}
        onOk={confirmDelete}
        confirmLoading={deleteTier.isPending}
      />
    </Page>
  );
};
