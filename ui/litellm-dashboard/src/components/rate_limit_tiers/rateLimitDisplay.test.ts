import { describe, expect, it } from "vitest";

import {
  formatLimit,
  formatUtilization,
  summarizeLimit,
  utilizationPercent,
  utilizationTone,
} from "./rateLimitDisplay";

describe("rateLimitDisplay", () => {
  it("writes large limits compactly and small ones in full", () => {
    expect(formatLimit(500_000)).toBe("500K");
    expect(formatLimit(1_250_000)).toBe("1.3M");
    expect(formatLimit(1_000)).toBe("1,000");
    expect(formatLimit(50)).toBe("50");
  });

  it("turns basis points into a percentage capped at 100", () => {
    expect(utilizationPercent(2500)).toBe(25);
    expect(formatUtilization(48)).toBe("0.5%");
    expect(formatUtilization(10_000)).toBe("100%");
    expect(utilizationPercent(12_000)).toBe(100);
  });

  it("warns from 80% and marks a saturated limit as full", () => {
    expect(utilizationTone(7_999)).toBe("ok");
    expect(utilizationTone(8_000)).toBe("warn");
    expect(utilizationTone(10_000)).toBe("full");
  });

  it("summarizes only the limits a tier sets", () => {
    expect(summarizeLimit({ rpm: 50, itpm: null, otpm: 8_000 })).toBe("RPM 50 · Output TPM 8,000");
    expect(summarizeLimit({ rpm: null, itpm: null, otpm: null })).toBe("None");
    expect(summarizeLimit(null)).toBe("None");
  });
});
