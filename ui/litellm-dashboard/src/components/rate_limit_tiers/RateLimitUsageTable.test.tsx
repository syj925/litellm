import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ModelTierUsage } from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { RateLimitUsageTable } from "./RateLimitUsageTable";

const MODELS: ModelTierUsage[] = [
  {
    model: "claude-opus",
    uses_default_limits: false,
    metrics: [
      { metric: "rpm", limit: 10, tier_limit: 50, peak_utilization_bps: 5_000, peak_used: 5 },
      { metric: "otpm", limit: 80_000, tier_limit: 80_000, peak_utilization_bps: 10_000, peak_used: 80_000 },
    ],
  },
  {
    model: "unlisted-model",
    uses_default_limits: true,
    metrics: [{ metric: "rpm", limit: 5, tier_limit: 5, peak_utilization_bps: 0, peak_used: 0 }],
  },
];

describe("RateLimitUsageTable", () => {
  it("shows each limit's peak, the usage at that peak, and the tier ceiling when the org lowered it", () => {
    render(<RateLimitUsageTable models={MODELS} />);

    expect(screen.getAllByRole("meter", { name: "Output tokens per minute peak utilization" })[0]).toHaveAttribute(
      "aria-valuenow",
      "100",
    );
    expect(screen.getByText("50%")).toBeInTheDocument();
    expect(screen.getByText("Tier allows 50")).toBeInTheDocument();
    expect(screen.queryByText("Tier allows 80K")).not.toBeInTheDocument();
    expect(screen.getByText("Default limits")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit limits/ })).not.toBeInTheDocument();
  });

  it("offers an edit button per model that hands back the model", () => {
    const onEdit = vi.fn();
    render(<RateLimitUsageTable models={MODELS} onEdit={onEdit} />);

    fireEvent.click(screen.getByRole("button", { name: "Edit limits for unlisted-model" }));

    expect(onEdit).toHaveBeenCalledWith(MODELS[1]);
  });
});
