"use client";

import { Pencil, Plus, Trash2, TriangleAlert, Waypoints } from "lucide-react";
import React, { useState } from "react";

import {
  type ChannelGroup,
  useChannelGroups,
  useDeleteChannelGroup,
} from "@/app/(dashboard)/hooks/channelGroups/useChannelGroups";
import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import DeleteResourceModal from "@/components/common_components/DeleteResourceModal";
import { Page, PageContent } from "@/components/shared/Page";
import { PageHeader, PageHeaderControls, PageHeaderDescription, PageHeaderTitle } from "@/components/shared/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { SimpleTooltip } from "@/components/ui/tooltip";
import { toast } from "@/lib/toast";
import { isProxyAdminRole } from "@/utils/roles";

import { ChannelGroupDialog } from "./ChannelGroupDialog";
import { deleteChannelGroupErrorMessage } from "./channelGroupForm";
import { formatMultiplier } from "./channelGroupPricing";

type DialogState = { readonly kind: "closed" } | { readonly kind: "open"; readonly group: ChannelGroup | null };

const COLUMN_COUNT = 6;

const MessageRow = ({ children }: { children: React.ReactNode }) => (
  <TableRow>
    <TableCell colSpan={COLUMN_COUNT} className="text-muted-foreground">
      {children}
    </TableCell>
  </TableRow>
);

const deleteBlockedReason = (group: ChannelGroup): string | null => {
  if (group.is_builtin) return "Built-in groups can't be deleted";
  if (group.key_count > 0 || group.deployment_count > 0) {
    return "Move this group's keys and deployments to another group before deleting it";
  }
  return null;
};

const PriceMismatch = ({ models }: { models: readonly string[] }) =>
  models.length === 0 ? null : (
    <div className="mt-1 flex items-start gap-1 text-xs text-warning">
      <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
      <span>Deployments price these models differently: {models.join(", ")}</span>
    </div>
  );

interface GroupRowsProps {
  groups: ReturnType<typeof useChannelGroups>;
  canModify: boolean;
  onEdit: (group: ChannelGroup) => void;
  onDelete: (group: ChannelGroup) => void;
}

const GroupActions = ({
  group,
  onEdit,
  onDelete,
}: { group: ChannelGroup } & Pick<GroupRowsProps, "onEdit" | "onDelete">) => {
  const blockedReason = deleteBlockedReason(group);
  const deleteButton = (
    <Button
      variant="ghost"
      size="icon"
      aria-label={`Delete ${group.display_name}`}
      disabled={blockedReason !== null}
      onClick={() => onDelete(group)}
    >
      <Trash2 className="size-4" />
    </Button>
  );
  return (
    <div className="flex gap-1">
      <Button variant="ghost" size="icon" aria-label={`Edit ${group.display_name}`} onClick={() => onEdit(group)}>
        <Pencil className="size-4" />
      </Button>
      {blockedReason === null ? (
        deleteButton
      ) : (
        <SimpleTooltip content={blockedReason}>
          <span>{deleteButton}</span>
        </SimpleTooltip>
      )}
    </div>
  );
};

const GroupRows = ({ groups, canModify, onEdit, onDelete }: GroupRowsProps) => {
  if (groups.isPending) return <MessageRow>Loading groups...</MessageRow>;
  if (groups.isError) return <MessageRow>Could not load channel groups.</MessageRow>;
  if (groups.data.length === 0) return <MessageRow>No channel groups yet</MessageRow>;
  return groups.data.map((group) => (
    <TableRow key={group.group_id}>
      <TableCell>
        <div className="flex items-center gap-2 font-medium text-foreground">
          {group.display_name}
          {group.is_builtin && <Badge variant="secondary">Built-in</Badge>}
        </div>
        <div className="font-mono text-xs text-muted-foreground">{group.group_id}</div>
        {group.description && <div className="text-xs text-muted-foreground">{group.description}</div>}
      </TableCell>
      <TableCell className="tabular-nums">{formatMultiplier(group.price_ratio)}</TableCell>
      <TableCell>
        <div className="text-sm text-muted-foreground">
          {group.model_names.length === 0 ? "No models yet" : group.model_names.join(", ")}
        </div>
        <PriceMismatch models={group.price_mismatch_models} />
      </TableCell>
      <TableCell className="tabular-nums">{group.deployment_count}</TableCell>
      <TableCell className="tabular-nums">{group.key_count}</TableCell>
      <TableCell>{canModify && <GroupActions group={group} onEdit={onEdit} onDelete={onDelete} />}</TableCell>
    </TableRow>
  ));
};

export const ChannelGroupsPanel = () => {
  const { userRole } = useAuthorized();
  const canModify = isProxyAdminRole(userRole ?? "");
  const groups = useChannelGroups();
  const deleteGroup = useDeleteChannelGroup();
  const [dialog, setDialog] = useState<DialogState>({ kind: "closed" });
  const [pendingDelete, setPendingDelete] = useState<ChannelGroup | null>(null);

  const confirmDelete = () => {
    if (pendingDelete === null) return;
    const { group_id, display_name } = pendingDelete;
    deleteGroup.mutate(group_id, {
      onSuccess: () => toast.success(`${display_name} deleted`),
      onError: (error) =>
        toast.error("Couldn't delete the group", { description: deleteChannelGroupErrorMessage(error, display_name) }),
      onSettled: () => setPendingDelete(null),
    });
  };

  return (
    <Page className="h-full">
      <PageHeader>
        <PageHeaderTitle>
          <Waypoints />
          Channel Groups
        </PageHeaderTitle>
        <PageHeaderDescription>
          A channel group is a pool of deployments plus a price ratio. A key in a group is only routed to that
          group&apos;s deployments. Add a deployment to a group from its Channel Groups field on the model form.
        </PageHeaderDescription>
        <PageHeaderControls>
          {canModify && (
            <Button onClick={() => setDialog({ kind: "open", group: null })}>
              <Plus className="size-4" />
              Create Group
            </Button>
          )}
        </PageHeaderControls>
      </PageHeader>
      <PageContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Group</TableHead>
              <TableHead>Price ratio</TableHead>
              <TableHead>Models</TableHead>
              <TableHead>Deployments</TableHead>
              <TableHead>Keys</TableHead>
              <TableHead className="w-24" />
            </TableRow>
          </TableHeader>
          <TableBody>
            <GroupRows
              groups={groups}
              canModify={canModify}
              onEdit={(group) => setDialog({ kind: "open", group })}
              onDelete={setPendingDelete}
            />
          </TableBody>
        </Table>
      </PageContent>
      <ChannelGroupDialog
        open={dialog.kind === "open"}
        onOpenChange={(open) => !open && setDialog({ kind: "closed" })}
        existingGroup={dialog.kind === "open" ? dialog.group : null}
      />
      <DeleteResourceModal
        isOpen={pendingDelete !== null}
        title="Delete channel group?"
        message="Keys can no longer be put in this group once it is deleted."
        resourceInformationTitle="Channel group"
        resourceInformation={[
          { label: "Name", value: pendingDelete?.display_name },
          { label: "Group ID", value: pendingDelete?.group_id, code: true },
        ]}
        onCancel={() => setPendingDelete(null)}
        onOk={confirmDelete}
        confirmLoading={deleteGroup.isPending}
      />
    </Page>
  );
};
