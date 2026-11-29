import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { OnboardingFormBody } from "./OnboardingFormBody";

const defaultProps = {
  variant: "signup" as const,
  userEmail: "test@example.com",
  isPending: false,
  claimError: null,
  onSubmit: vi.fn(),
};

describe("OnboardingFormBody", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it.each([
    ["signup", "Set your password", "Set password and continue"],
    ["reset_password", "Reset your password", "Reset password and continue"],
  ] as const)("asks the %s invitee to %s and submits with one clear action", (variant, heading, submit) => {
    render(<OnboardingFormBody {...defaultProps} variant={variant} />);
    expect(screen.getByRole("heading", { name: heading })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "🚅 LiteLLM" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: submit })).toHaveAttribute("type", "submit");
  });

  it.each(["signup", "reset_password"] as const)(
    "speaks to the invitee without operator wording or an enterprise upsell (%s)",
    (variant) => {
      render(<OnboardingFormBody {...defaultProps} variant={variant} />);
      expect(screen.queryByText(/Admin UI|Enterprise|Free Trial/)).not.toBeInTheDocument();
      expect(screen.queryByRole("link")).not.toBeInTheDocument();
    },
  );

  it("describes the password policy under the password field when one is configured", () => {
    render(
      <OnboardingFormBody
        {...defaultProps}
        passwordPolicy={{
          min_length: 12,
          require_uppercase: true,
          require_lowercase: true,
          require_numbers: true,
          require_special_characters: false,
        }}
      />,
    );
    expect(
      screen.getByText("At least 12 characters, with upper and lower case letters and a number"),
    ).toBeInTheDocument();
  });

  it("should pre-fill the email field with userEmail", async () => {
    render(<OnboardingFormBody {...defaultProps} userEmail="user@example.com" />);
    await waitFor(() => {
      expect(screen.getByLabelText("Email Address")).toHaveValue("user@example.com");
    });
  });

  it("should disable the email field", () => {
    render(<OnboardingFormBody {...defaultProps} />);
    expect(screen.getByLabelText("Email Address")).toBeDisabled();
  });

  it("should show claimError message when claimError is set", () => {
    render(<OnboardingFormBody {...defaultProps} claimError="Something went wrong" />);
    expect(screen.getByText("Something went wrong")).toBeInTheDocument();
  });

  it("should not show claimError message when claimError is null", () => {
    render(<OnboardingFormBody {...defaultProps} claimError={null} />);
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();
  });

  it("should show a loading indicator on the submit button when isPending is true", () => {
    render(<OnboardingFormBody {...defaultProps} isPending={true} />);
    // antd v5 renders a loading icon with aria-label="loading" inside the button
    expect(screen.getByRole("img", { name: "loading" })).toBeInTheDocument();
  });

  it("should call onSubmit with the typed password on form submit", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<OnboardingFormBody {...defaultProps} onSubmit={onSubmit} />);

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "mypassword" } });
    await user.click(screen.getByRole("button", { name: "Set password and continue" }));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ password: "mypassword" }));
    });
  });
});
