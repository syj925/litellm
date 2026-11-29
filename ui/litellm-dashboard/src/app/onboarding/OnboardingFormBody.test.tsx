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

  it("should show 'Sign Up' heading for signup variant", () => {
    render(<OnboardingFormBody {...defaultProps} />);
    expect(screen.getByRole("heading", { name: "Sign Up" })).toBeInTheDocument();
  });

  it("should show 'Reset Password' heading for reset_password variant", () => {
    render(<OnboardingFormBody {...defaultProps} variant="reset_password" />);
    expect(screen.getByRole("heading", { name: "Reset Password" })).toBeInTheDocument();
  });

  it.each(["signup", "reset_password"] as const)(
    "speaks to the invitee without vendor branding or upsells for %s",
    (variant) => {
      const { container } = render(<OnboardingFormBody {...defaultProps} variant={variant} />);
      expect(container).not.toHaveTextContent(/LiteLLM|Admin UI|SSO|Enterprise|Free Trial/);
      expect(screen.queryByRole("link")).not.toBeInTheDocument();
    },
  );

  it("shows the password rules from the policy instead of the generic hint", () => {
    render(
      <OnboardingFormBody
        {...defaultProps}
        passwordPolicy={{
          min_length: 14,
          require_uppercase: true,
          require_lowercase: true,
          require_numbers: true,
          require_special_characters: true,
        }}
      />,
    );
    expect(
      screen.getByText("At least 14 characters, with upper and lower case letters, a number and a symbol"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Create a password for your account")).not.toBeInTheDocument();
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
    await user.click(screen.getByRole("button", { name: /sign up/i }));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ password: "mypassword" }));
    });
  });

  it("should show 'Reset Password' on the submit button for reset_password variant", () => {
    render(<OnboardingFormBody {...defaultProps} variant="reset_password" />);
    expect(screen.getByRole("button", { name: /reset password/i })).toBeInTheDocument();
  });
});
