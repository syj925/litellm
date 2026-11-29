import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { type ChannelGroup, useChannelGroups } from "@/app/(dashboard)/hooks/channelGroups/useChannelGroups";

import { ChannelGroupBadges, ChannelGroupPicker } from "./ChannelGroupPicker";

vi.mock("@/app/(dashboard)/hooks/channelGroups/useChannelGroups", () => ({ useChannelGroups: vi.fn() }));

const group = (groupId: string, displayName: string): ChannelGroup => ({
  group_id: groupId,
  display_name: displayName,
  description: null,
  price_ratio: 1,
  is_builtin: true,
  created_at: "2026-11-29T00:00:00Z",
  created_by: "system",
  updated_at: "2026-11-29T00:00:00Z",
  updated_by: "system",
  model_names: [],
  deployment_count: 0,
  key_count: 0,
  price_mismatch_models: [],
});

const BUILTINS = [group("claude-official", "Claude 官转"), group("aws-bedrock", "AWS Bedrock")];

const listResult = (data: ChannelGroup[]) =>
  ({ isPending: false, isError: false, data }) as unknown as ReturnType<typeof useChannelGroups>;

beforeEach(() => {
  vi.mocked(useChannelGroups).mockReturnValue(listResult(BUILTINS));
});

describe("ChannelGroupPicker", () => {
  it("labels each group by its display name and ticks the groups the deployment is in", () => {
    render(<ChannelGroupPicker value={["aws-bedrock"]} onChange={vi.fn()} />);

    expect(screen.getByRole("checkbox", { name: /^AWS Bedrock/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /^Claude 官转/ })).not.toBeChecked();
    expect(screen.getAllByText("Built-in")).toHaveLength(2);
  });

  it("stores the slug of a picked group and keeps legacy access groups", async () => {
    const onChange = vi.fn();
    render(<ChannelGroupPicker value={["sales-team"]} onChange={onChange} />);

    await userEvent.click(screen.getByRole("checkbox", { name: /^Claude 官转/ }));

    expect(onChange).toHaveBeenCalledWith(["sales-team", "claude-official"]);
    expect(screen.getByText("Other access groups on this model are kept: sales-team")).toBeInTheDocument();
  });

  it("unticking a group removes only its slug", async () => {
    const onChange = vi.fn();
    render(<ChannelGroupPicker value={["sales-team", "aws-bedrock"]} onChange={onChange} />);

    await userEvent.click(screen.getByRole("checkbox", { name: /^AWS Bedrock/ }));

    expect(onChange).toHaveBeenCalledWith(["sales-team"]);
  });

  it("tells a role that can't read the groups that only proxy admins can change them", () => {
    vi.mocked(useChannelGroups).mockReturnValue({
      isPending: true,
      isError: false,
      fetchStatus: "idle",
    } as unknown as ReturnType<typeof useChannelGroups>);
    render(<ChannelGroupPicker value={["aws-bedrock"]} onChange={vi.fn()} />);

    expect(screen.getByText("Only proxy admins can change channel groups.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("points to the Channel Groups page when there are no groups", () => {
    vi.mocked(useChannelGroups).mockReturnValue(listResult([]));
    render(<ChannelGroupPicker value={[]} onChange={vi.fn()} />);

    expect(screen.getByRole("link", { name: "Create one on the Channel Groups page" })).toBeInTheDocument();
    expect(screen.queryByText("No access groups found")).not.toBeInTheDocument();
  });
});

describe("ChannelGroupBadges", () => {
  it("shows channel groups by display name and legacy access groups as stored", () => {
    render(<ChannelGroupBadges accessGroups={["aws-bedrock", "sales-team"]} />);

    expect(screen.getByText("AWS Bedrock")).toBeInTheDocument();
    expect(screen.getByText("sales-team")).toBeInTheDocument();
    expect(screen.queryByText("aws-bedrock")).not.toBeInTheDocument();
  });
});
