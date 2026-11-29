"use client";

import { useUIConfig } from "@/app/(dashboard)/hooks/uiConfig/useUIConfig";
import { AuthCard } from "@/app/login/AuthCard";
import LoadingScreen from "@/components/common_components/LoadingScreen";
import { getUiPageUrl, type UiPasswordPolicy } from "@/components/networking";
import { describePasswordPolicy } from "@/utils/passwordPolicy";
import { Alert, AlertDescription, AlertTitle } from "@/components/shared/Alert";
import { FormField } from "@/components/shared/form/FormField";
import { PasswordInput } from "@/components/shared/PasswordInput";
import { Button } from "@/components/ui/button";
import { FieldGroup } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { UiLoadingSpinner } from "@/components/ui/ui-loading-spinner";
import { useZodForm } from "@/lib/forms/useZodForm";
import { fetchClient } from "@/lib/http/api";
import { ApiError } from "@/lib/http/client";
import { clearTokenCookies, getCookieFromDocument, storeLoginToken } from "@/utils/cookieUtils";
import { isJwtExpired } from "@/utils/jwtUtils";
import { uiHref } from "@/utils/uiHref";
import { useMutation } from "@tanstack/react-query";
import { CircleAlert, Info } from "lucide-react";
import { useEffect } from "react";
import { z } from "zod";

const signupSchema = z
  .object({
    email: z.email("Please enter a valid email"),
    password: z.string().min(1, "Please enter a password"),
    confirmPassword: z.string().min(1, "Please confirm your password"),
  })
  .refine((values) => values.password === values.confirmPassword, {
    message: "Passwords don't match",
    path: ["confirmPassword"],
  });

type SignupFormValues = z.infer<typeof signupSchema>;

const signupResponseSchema = z.object({ token: z.string().min(1), redirect_url: z.string().min(1) });

type SignupResponse = z.infer<typeof signupResponseSchema>;

const signUp = async ({ email, password }: SignupFormValues): Promise<SignupResponse> => {
  const { data } = await fetchClient.POST("/onboarding/signup", { body: { email, password } });
  return signupResponseSchema.parse(data);
};

const signInHref = () => uiHref("login/");

function SignInLink() {
  return (
    <a href={signInHref()} className="font-medium text-primary underline-offset-4 hover:underline">
      Sign in
    </a>
  );
}

function SignupUnavailable() {
  return (
    <AuthCard>
      <Alert variant="info">
        <Info />
        <AlertTitle>Sign-up isn&apos;t available</AlertTitle>
        <AlertDescription>Contact the administrator for access.</AlertDescription>
      </Alert>
      <p className="text-center text-sm text-muted-foreground">
        Already have an account? <SignInLink />
      </p>
    </AuthCard>
  );
}

function EmailTakenError() {
  return (
    <Alert variant="error">
      <CircleAlert />
      <AlertTitle>An account with this email already exists.</AlertTitle>
      <AlertDescription>
        <a href={signInHref()} className="font-medium text-primary underline-offset-4 hover:underline">
          Sign in instead
        </a>
      </AlertDescription>
    </Alert>
  );
}

function SignupError({ error }: { error: Error }) {
  if (error instanceof ApiError && error.status === 409) {
    return <EmailTakenError />;
  }
  return (
    <Alert variant="error">
      <CircleAlert />
      <AlertTitle>{error.message}</AlertTitle>
    </Alert>
  );
}

function SignupForm({ passwordPolicy }: { passwordPolicy: UiPasswordPolicy | null | undefined }) {
  const form = useZodForm(signupSchema, { defaultValues: { email: "", password: "", confirmPassword: "" } });
  const signup = useMutation({
    mutationFn: signUp,
    onSuccess: ({ token, redirect_url }) => {
      clearTokenCookies();
      storeLoginToken(token);
      window.location.href = getUiPageUrl(redirect_url);
    },
  });
  const isPending = signup.isPending;

  return (
    <AuthCard>
      <div className="text-center">
        <h3 className="text-2xl font-semibold text-foreground">Create your account</h3>
      </div>

      {signup.error && <SignupError error={signup.error} />}

      <form onSubmit={form.handleSubmit((values) => signup.mutate(values))}>
        <FieldGroup>
          <FormField control={form.control} name="email" label="Email">
            {({ ref, ...field }) => (
              <Input
                {...field}
                ref={ref}
                type="email"
                placeholder="you@example.com"
                autoComplete="email"
                disabled={isPending}
                className="h-10 rounded-md"
              />
            )}
          </FormField>

          <FormField
            control={form.control}
            name="password"
            label="Password"
            description={describePasswordPolicy(passwordPolicy)}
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

          <FormField control={form.control} name="confirmPassword" label="Confirm password">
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
            Create account
          </Button>
        </FieldGroup>
      </form>

      <p className="text-center text-sm text-muted-foreground">
        Already have an account? <SignInLink />
      </p>
    </AuthCard>
  );
}

export default function SignupPage() {
  const { data: uiConfig, isLoading } = useUIConfig();
  const token = getCookieFromDocument("token");
  const hasSession = token !== null && !isJwtExpired(token);

  useEffect(() => {
    if (hasSession && !isLoading) {
      window.location.replace(uiHref(""));
    }
  }, [hasSession, isLoading]);

  if (isLoading || hasSession) {
    return <LoadingScreen />;
  }
  if (!uiConfig?.self_signup_enabled) {
    return <SignupUnavailable />;
  }
  return <SignupForm passwordPolicy={uiConfig.password_policy} />;
}
