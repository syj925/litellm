import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  EMPTY_DAILY_ACTIVITY_METADATA,
  type DailyActivityAggregatedResponse,
  type DailyActivityRequest,
  type KeySpendActivityRow,
} from "@/components/UsagePage/dailyActivityApi";

const { mockDailyActivityAggregatedCall, mockCacheLeakageKeysCall, mockGetGeneralSettingsCall } = vi.hoisted(() => ({
  mockDailyActivityAggregatedCall: vi.fn(),
  mockCacheLeakageKeysCall: vi.fn(),
  mockGetGeneralSettingsCall: vi.fn(),
}));

vi.mock("@/components/networking", () => ({
  dailyActivityAggregatedCall: mockDailyActivityAggregatedCall,
  cacheLeakageKeysCall: mockCacheLeakageKeysCall,
  getGeneralSettingsCall: mockGetGeneralSettingsCall,
}));

import { CacheAnalysisPage } from "./CacheAnalysisPage";

const DAY_MS = 24 * 60 * 60 * 1000;

const activityResponse: DailyActivityAggregatedResponse = {
  results: [],
  metadata: {
    ...EMPTY_DAILY_ACTIVITY_METADATA,
    total_prompt_tokens: 50_000,
    total_cache_read_input_tokens: 12_500,
    total_prompt_caching_savings_spend: 3.5,
  },
};

const leakingKey: KeySpendActivityRow = {
  api_key: "hashed-key-1",
  metrics: {
    spend: 0,
    prompt_tokens: 9_000,
    completion_tokens: 0,
    total_tokens: 9_000,
    api_requests: 3,
    successful_requests: 3,
    failed_requests: 0,
    cache_read_input_tokens: 0,
    cache_creation_input_tokens: 0,
  },
  metadata: { key_alias: "billing-bot", team_id: null },
};

const lastActivityRequest = (): DailyActivityRequest => mockDailyActivityAggregatedCall.mock.calls.at(-1)?.[1];

describe("CacheAnalysisPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockDailyActivityAggregatedCall.mockResolvedValue(activityResponse);
    mockCacheLeakageKeysCall.mockResolvedValue({ api_keys: [leakingKey] });
  });

  it("shows the caller's cache stats for the last 7 days next to their leaking keys", async () => {
    render(<CacheAnalysisPage accessToken="token" userId="u1" userRole="internal_user" />);

    expect(await screen.findByText("12,500")).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Input served from cache" })).getByText("25.0%")).toBeVisible();
    expect(screen.getByRole("meter", { name: "Input served from cache" })).toHaveAttribute("aria-valuenow", "25");
    expect(within(screen.getByRole("group", { name: "Estimated cache savings" })).getByText("$3.50")).toBeVisible();
    expect(await screen.findByText("billing-bot")).toBeInTheDocument();

    const request = lastActivityRequest();
    expect(mockDailyActivityAggregatedCall).toHaveBeenCalledWith(
      "user",
      expect.objectContaining({ entityIds: ["u1"] }),
    );
    expect(request.endTime.getTime() - request.startTime.getTime()).toBe(7 * DAY_MS);
    expect(mockCacheLeakageKeysCall).toHaveBeenCalledWith(expect.objectContaining({ entityIds: ["u1"] }));
    expect(mockGetGeneralSettingsCall).not.toHaveBeenCalled();
  });

  it("warns that the stats may be incomplete when daily activity fails to load", async () => {
    mockDailyActivityAggregatedCall.mockRejectedValue(new Error("boom"));

    render(<CacheAnalysisPage accessToken="token" userId="u1" userRole="internal_user" />);

    expect(await screen.findByText(/Fetching cache usage failed/)).toBeInTheDocument();
  });
});
