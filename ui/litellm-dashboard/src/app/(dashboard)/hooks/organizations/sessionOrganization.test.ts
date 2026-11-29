import { describe, expect, it } from "vitest";

import { sessionOrganization } from "./sessionOrganization";

describe("sessionOrganization", () => {
  it("returns the organization of a member of exactly one", () => {
    expect(sessionOrganization([{ organization_id: "org-1" }])).toEqual({ organization_id: "org-1" });
  });

  it.each([
    ["no list yet", undefined],
    ["no organizations", []],
    ["several organizations", [{ organization_id: "org-1" }, { organization_id: "org-2" }]],
  ])("returns null when the session is not bound to one organization (%s)", (_, organizations) => {
    expect(sessionOrganization(organizations)).toBeNull();
  });
});
