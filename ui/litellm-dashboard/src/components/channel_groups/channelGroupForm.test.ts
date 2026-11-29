import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/http/client";

import {
  buildChannelGroupBody,
  deleteChannelGroupErrorMessage,
  emptyChannelGroupForm,
  saveChannelGroupErrorMessage,
} from "./channelGroupForm";

const form = (overrides: Partial<typeof emptyChannelGroupForm>) => ({
  ...emptyChannelGroupForm,
  groupId: "aws-bedrock",
  displayName: "AWS Bedrock",
  ...overrides,
});

describe("buildChannelGroupBody", () => {
  it("trims the fields and sends an empty description as null", () => {
    expect(
      buildChannelGroupBody(form({ groupId: " aws-bedrock ", displayName: " AWS Bedrock ", priceRatio: "1.5" })),
    ).toEqual({
      kind: "valid",
      body: { group_id: "aws-bedrock", display_name: "AWS Bedrock", description: null, price_ratio: 1.5 },
    });
  });

  it.each(["AWS", "-bedrock", "aws_bedrock", "", "a".repeat(64)])("rejects the group ID %j", (groupId) => {
    expect(buildChannelGroupBody(form({ groupId }))).toMatchObject({ kind: "invalid", field: "groupId" });
  });

  it("accepts a 63 character group ID", () => {
    expect(buildChannelGroupBody(form({ groupId: "a".repeat(63) })).kind).toBe("valid");
  });

  it("requires a display name", () => {
    expect(buildChannelGroupBody(form({ displayName: "  " }))).toMatchObject({ kind: "invalid", field: "displayName" });
  });

  it.each(["0", "-1", "100.01", "", "abc", "Infinity"])("rejects the price ratio %j", (priceRatio) => {
    expect(buildChannelGroupBody(form({ priceRatio }))).toMatchObject({ kind: "invalid", field: "priceRatio" });
  });

  it("accepts the largest allowed price ratio", () => {
    expect(buildChannelGroupBody(form({ priceRatio: "100" })).kind).toBe("valid");
  });
});

describe("deleteChannelGroupErrorMessage", () => {
  it("says how many keys and deployments still use the group", () => {
    const error = new ApiError("in use", 409, {
      detail: { error: "Channel group x is still used", key_count: 3, deployment_count: 1 },
    });

    expect(deleteChannelGroupErrorMessage(error, "AWS Bedrock")).toBe(
      "AWS Bedrock is still used by 3 keys and 1 deployment. Move them to another group first",
    );
  });

  it("leaves out a count of zero", () => {
    const error = new ApiError("in use", 409, { detail: { key_count: 1, deployment_count: 0 } });

    expect(deleteChannelGroupErrorMessage(error, "AWS Bedrock")).toBe(
      "AWS Bedrock is still used by 1 key. Move them to another group first",
    );
  });

  it("explains that a built-in group can't be deleted", () => {
    expect(deleteChannelGroupErrorMessage(new ApiError("builtin", 400, {}), "Claude 官转")).toBe(
      "Claude 官转 is a built-in group and can't be deleted",
    );
  });

  it("says the group is gone when it was already deleted", () => {
    expect(deleteChannelGroupErrorMessage(new ApiError("missing", 404, {}), "AWS Bedrock")).toContain(
      "no longer exists",
    );
  });

  it("falls back to the server message for other failures", () => {
    expect(deleteChannelGroupErrorMessage(new ApiError("Database unavailable", 503, {}), "AWS Bedrock")).toBe(
      "Database unavailable",
    );
  });
});

describe("saveChannelGroupErrorMessage", () => {
  it("names the duplicate group ID", () => {
    expect(saveChannelGroupErrorMessage(new ApiError("exists", 409, {}), "aws-bedrock")).toBe(
      "A group with ID aws-bedrock already exists",
    );
  });

  it("passes the server's validation message through", () => {
    const error = new ApiError("price_ratio: Input should be less than or equal to 100", 422, {});

    expect(saveChannelGroupErrorMessage(error, "aws-bedrock")).toBe(
      "price_ratio: Input should be less than or equal to 100",
    );
  });
});
