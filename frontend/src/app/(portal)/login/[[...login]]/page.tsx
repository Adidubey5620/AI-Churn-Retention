import { SignIn } from "@clerk/nextjs";
import React from "react";
import { AuthShell } from "@/components/Portal/AuthShell";
import { CLERK_DARK_APPEARANCE } from "@/lib/clerk-appearance";

export default function LoginPage(): React.JSX.Element {
  return (
    <AuthShell
      title="Sign in to Churn-Rescue"
      subtitle="Access your retention policies, Stripe Connect status, and live commission ledger."
    >
      <SignIn
        routing="path"
        path="/login"
        signUpUrl="/signup"
        forceRedirectUrl="/dashboard"
        appearance={CLERK_DARK_APPEARANCE}
      />
    </AuthShell>
  );
}
