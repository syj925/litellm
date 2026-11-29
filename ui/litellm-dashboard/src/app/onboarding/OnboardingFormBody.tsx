import React from "react";
import { CircleAlert } from "lucide-react";
import { z } from "zod";
import { AuthCard } from "@/app/login/AuthCard";
import { Alert, AlertTitle } from "@/components/shared/Alert";
import { PasswordInput } from "@/components/shared/PasswordInput";
import { Field, FieldLabel, FieldGroup } from "@/components/ui/field";
import { FormField } from "@/components/shared/form/FormField";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";
import { useZodForm } from "@/lib/forms/useZodForm";
import type { UiPasswordPolicy } from "@/components/networking";
import { describePasswordPolicy } from "@/utils/passwordPolicy";

type OnboardingFormBodyProps = {
  variant: "signup" | "reset_password";
  userEmail: string;
  isPending: boolean;
  claimError: string | null;
  passwordPolicy?: UiPasswordPolicy | null;
  onSubmit: (values: { password: string }) => void;
};

const onboardingSchema = z.object({
  password: z.string().min(1, "password required to sign up"),
});

type OnboardingFormValues = z.infer<typeof onboardingSchema>;

const COPY = {
  signup: {
    heading: "Set your password",
    intro: "Set a password to finish setting up your account.",
    passwordHint: "Create a password for your account",
    submit: "Set password and continue",
  },
  reset_password: {
    heading: "Reset your password",
    intro: "Choose a new password for your account.",
    passwordHint: "Enter your new password",
    submit: "Reset password and continue",
  },
} as const;

export function OnboardingFormBody({
  variant,
  userEmail,
  isPending,
  claimError,
  passwordPolicy,
  onSubmit,
}: OnboardingFormBodyProps) {
  const form = useZodForm(onboardingSchema, { defaultValues: { password: "" } });
  const emailFieldId = React.useId();
  const copy = COPY[variant];

  const handleSubmit = (values: OnboardingFormValues) => onSubmit({ password: values.password });

  return (
    <AuthCard>
      <div className="text-center">
        <h3 className="text-2xl font-semibold text-foreground">{copy.heading}</h3>
        <p className="mt-1 text-sm text-muted-foreground">{copy.intro}</p>
      </div>

      {claimError && (
        <Alert variant="error">
          <CircleAlert />
          <AlertTitle>{claimError}</AlertTitle>
        </Alert>
      )}

      <form onSubmit={form.handleSubmit(handleSubmit)}>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor={emailFieldId}>Email Address</FieldLabel>
            <Input id={emailFieldId} type="email" value={userEmail} readOnly disabled className="h-10 rounded-md" />
          </Field>

          <FormField
            control={form.control}
            name="password"
            label="Password"
            description={passwordPolicy ? describePasswordPolicy(passwordPolicy) : copy.passwordHint}
          >
            {({ ref, ...field }) => (
              <PasswordInput
                {...field}
                ref={ref}
                autoComplete="new-password"
                disabled={isPending}
                groupClassName="h-10"
              />
            )}
          </FormField>

          <Button type="submit" size="lg" disabled={isPending} className="w-full">
            {isPending && <UiLoadingSpinner className="size-4" role="img" aria-label="loading" />}
            {copy.submit}
          </Button>
        </FieldGroup>
      </form>
    </AuthCard>
  );
}
