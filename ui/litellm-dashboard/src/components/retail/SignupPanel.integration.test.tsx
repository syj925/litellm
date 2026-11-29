import { screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { renderWithProviders } from "../../../tests/test-utils";
import SignupPanel from "./SignupPanel";

const retailRequest = vi.hoisted(() => vi.fn());
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  retailRequest: (...args: unknown[]) => retailRequest(...args),
}));
vi.mock("next/font/local", () => ({ default: () => ({ variable: "public-font" }) }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ authLoading: false }) }));

beforeEach(() => {
  retailRequest.mockReset();
});

it("tells the visitor the password rules the gateway enforces before they submit", async () => {
  retailRequest.mockResolvedValue({
    registration_enabled: true,
    currency: "USD",
    password_policy: {
      min_length: 12,
      require_uppercase: true,
      require_lowercase: false,
      require_numbers: true,
      require_special_characters: false,
    },
  });
  renderWithProviders(<SignupPanel />);
  const password = await screen.findByLabelText("Password");
  expect(password).toHaveAccessibleDescription("At least 12 characters, with an uppercase letter and a number");
});
