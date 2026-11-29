import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  type ChannelGroup,
  useChannelGroups,
  useDeleteChannelGroup,
  useSaveChannelGroup,
} from "@/app/(dashboard)/hooks/channelGroups/useChannelGroups";
import { ApiError } from "@/lib/http/client";
import { toast } from "@/lib/toast";

import { ChannelGroupsPanel } from "./ChannelGroupsPanel";

vi.mock("@/app/(dashboard)/hooks/channelGroups/useChannelGroups", () => ({
  useChannelGroups: vi.fn(),
  useDeleteChannelGroup: vi.fn(),
  useSaveChannelGroup: vi.fn(),
}));
vi.mock("@/app/(dashboard)/hooks/useAuthorized", () => ({ default: () => ({ userRole: "Admin" }) }));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), fromError: vi.fn() } }));

const group = (overrides: Partial<ChannelGroup>): ChannelGroup => ({
  group_id: "partner-relay",
  display_name: "Partner relay",
  description: null,
  price_ratio: 1.2,
  is_builtin: false,
  created_at: "2026-11-29T00:00:00Z",
  created_by: "admin",
  updated_at: "2026-11-29T00:00:00Z",
  updated_by: "admin",
  model_names: [],
  deployment_count: 0,
  key_count: 0,
  price_mismatch_models: [],
  ...overrides,
});

const deleteMutate = vi.fn();

const showGroups = (groups: ChannelGroup[]) =>
  vi
    .mocked(useChannelGroups)
    .mockReturnValue({ isPending: false, isError: false, data: groups } as unknown as ReturnType<
      typeof useChannelGroups
    >);

beforeEach(() => {
  deleteMutate.mockReset();
  vi.mocked(toast.error).mockReset();
  vi.mocked(useDeleteChannelGroup).mockReturnValue({ mutate: deleteMutate, isPending: false } as unknown as ReturnType<
    typeof useDeleteChannelGroup
  >);
  vi.mocked(useSaveChannelGroup).mockReturnValue({ mutate: vi.fn(), isPending: false } as unknown as ReturnType<
    typeof useSaveChannelGroup
  >);
});

describe("ChannelGroupsPanel", () => {
  it("does not offer to delete a built-in group or a group that keys still use", () => {
    showGroups([
      group({ group_id: "aws-bedrock", display_name: "AWS Bedrock", is_builtin: true }),
      group({ key_count: 2 }),
    ]);
    render(<ChannelGroupsPanel />);

    expect(screen.getByRole("button", { name: "Delete AWS Bedrock" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete Partner relay" })).toBeDisabled();
  });

  it("warns about models whose deployments are priced differently", () => {
    showGroups([group({ model_names: ["claude-sonnet"], price_mismatch_models: ["claude-sonnet"] })]);
    render(<ChannelGroupsPanel />);

    expect(screen.getByText("Deployments price these models differently: claude-sonnet")).toBeInTheDocument();
  });

  it("explains a refused delete with the keys and deployments that still use the group", async () => {
    showGroups([group({})]);
    deleteMutate.mockImplementation((_groupId: string, { onError, onSettled }) => {
      onError(new ApiError("in use", 409, { detail: { error: "in use", key_count: 1, deployment_count: 2 } }));
      onSettled();
    });
    render(<ChannelGroupsPanel />);

    await userEvent.click(screen.getByRole("button", { name: "Delete Partner relay" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));

    expect(deleteMutate).toHaveBeenCalledWith("partner-relay", expect.anything());
    expect(toast.error).toHaveBeenCalledWith("Couldn't delete the group", {
      description: "Partner relay is still used by 1 key and 2 deployments. Move them to another group first",
    });
  });
});
