"use client";

import { useOrganizations } from "@/app/(dashboard)/hooks/organizations/useOrganizations";
import { getProxyBaseUrl } from "@/components/networking";
import OnboardingModal from "@/components/onboarding_link";
import { Alert, AlertTitle } from "@/components/shared/Alert";
import { FormField } from "@/components/shared/form/FormField";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FieldGroup } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";
import { useZodForm } from "@/lib/forms/useZodForm";
import { fetchClient } from "@/lib/http/api";
import { extractProxyErrorMessage } from "@/lib/http/client";
import type { components } from "@/lib/http/schema";
import { organizationsAdministeredBy } from "@/utils/roles";
import { useMutation } from "@tanstack/react-query";
import { CircleAlert, UserPlus } from "lucide-react";
import { useState } from "react";
import { z } from "zod";

type MemberInviteRequest = components["schemas"]["MemberInviteRequest"];
type MemberInviteResponse = components["schemas"]["MemberInviteResponse"];
type InviteRole = MemberInviteRequest["role"];

export interface InviteOrganization {
  organization_id: string;
  organization_alias: string;
}

const ROLE_OPTIONS: ReadonlyArray<{ value: InviteRole; label: string }> = [
  { value: "admin", label: "Organization admin" },
  { value: "member", label: "Member" },
  { value: "viewer", label: "Viewer" },
];

const inviteSchema = z.object({
  organization_id: z.string().min(1, "Please choose an organization"),
  email: z.email("Please enter a valid email"),
  role: z.enum(["admin", "member", "viewer"]),
});

type InviteFormValues = z.infer<typeof inviteSchema>;

const inviteMember = async (body: MemberInviteRequest): Promise<MemberInviteResponse> => {
  const { data } = await fetchClient.POST("/organization/member_invite", { body });
  if (data === undefined) {
    throw new Error("The invite response was empty");
  }
  return data;
};

const optionItems = (options: ReadonlyArray<{ value: string; label: string }>) =>
  Object.fromEntries(options.map((option) => [option.value, option.label]));

interface InviteFormProps {
  organizations: readonly InviteOrganization[];
  onCancel: () => void;
  onInvited: (invite: MemberInviteResponse) => void;
}

function InviteForm({ organizations, onCancel, onInvited }: InviteFormProps) {
  const form = useZodForm(inviteSchema, {
    defaultValues: { organization_id: organizations[0]?.organization_id ?? "", email: "", role: "member" },
  });
  const invite = useMutation({ mutationFn: inviteMember, onSuccess: onInvited });
  const organizationOptions = organizations.map((org) => ({
    value: org.organization_id,
    label: org.organization_alias || org.organization_id,
  }));

  return (
    <form onSubmit={form.handleSubmit((values: InviteFormValues) => invite.mutate(values))}>
      <FieldGroup>
        {invite.error && (
          <Alert variant="error">
            <CircleAlert />
            <AlertTitle>{extractProxyErrorMessage(invite.error)}</AlertTitle>
          </Alert>
        )}

        {organizations.length > 1 && (
          <FormField control={form.control} name="organization_id" label="Organization">
            {({ id, value, onChange }) => (
              <Select
                items={optionItems(organizationOptions)}
                value={value || null}
                onValueChange={(selected: string | null) => onChange(selected ?? "")}
              >
                <SelectTrigger id={id} className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {organizationOptions.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </FormField>
        )}

        <FormField control={form.control} name="email" label="Email">
          {({ ref, ...field }) => (
            <Input
              {...field}
              ref={ref}
              type="email"
              placeholder="teammate@example.com"
              autoComplete="off"
              disabled={invite.isPending}
            />
          )}
        </FormField>

        <FormField control={form.control} name="role" label="Role">
          {({ id, value, onChange }) => (
            <Select
              items={optionItems(ROLE_OPTIONS)}
              value={value}
              onValueChange={(selected: InviteRole | null) => selected !== null && onChange(selected)}
            >
              <SelectTrigger id={id} className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {ROLE_OPTIONS.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </FormField>

        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onCancel} disabled={invite.isPending}>
            Cancel
          </Button>
          <Button type="submit" disabled={invite.isPending}>
            {invite.isPending && <UiLoadingSpinner className="size-4" />}
            Send invite
          </Button>
        </div>
      </FieldGroup>
    </form>
  );
}

interface InviteMemberModalProps {
  open: boolean;
  onClose: () => void;
  organizations: readonly InviteOrganization[];
  onInvited?: () => void;
}

export default function InviteMemberModal({ open, onClose, organizations, onInvited }: InviteMemberModalProps) {
  const [invite, setInvite] = useState<MemberInviteResponse | null>(null);

  const close = () => {
    setInvite(null);
    onClose();
  };

  if (invite !== null) {
    return (
      <OnboardingModal
        isInvitationLinkModalVisible={open}
        setIsInvitationLinkModalVisible={close}
        baseUrl={getProxyBaseUrl()}
        invitationLinkData={{ id: invite.invitation_id, user_id: invite.user_id, has_user_setup_sso: false }}
        modalType="teammateInvitation"
      />
    );
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !next && close()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Invite a teammate</DialogTitle>
          <DialogDescription>You&apos;ll get a link to send them so they can set a password.</DialogDescription>
        </DialogHeader>
        <InviteForm
          organizations={organizations}
          onCancel={close}
          onInvited={(created) => {
            setInvite(created);
            onInvited?.();
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

interface InviteTeammateButtonProps {
  userId: string | null;
  onInvited?: () => void;
}

export function InviteTeammateButton({ userId, onInvited }: InviteTeammateButtonProps) {
  const [open, setOpen] = useState(false);
  const { data: organizations } = useOrganizations();
  const administered = organizationsAdministeredBy(organizations, userId);

  if (administered.length === 0) {
    return null;
  }

  return (
    <>
      <Button type="button" onClick={() => setOpen(true)}>
        <UserPlus className="size-4" />
        Invite teammate
      </Button>
      <InviteMemberModal
        open={open}
        onClose={() => setOpen(false)}
        organizations={administered}
        onInvited={onInvited}
      />
    </>
  );
}
