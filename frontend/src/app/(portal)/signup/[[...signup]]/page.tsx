import { SignUp } from "@clerk/nextjs";
import React from "react";
import { AuthShell } from "@/components/Portal/AuthShell";
import { CLERK_DARK_APPEARANCE } from "@/lib/clerk-appearance";

export default function SignupPage(): React.JSX.Element {
  return (
    <AuthShell
      title="Create your Founder Workspace"
      subtitle="Set up Stripe Connect retention flows, HMAC embed tokens, and guardrails in minutes."
    >
      <SignUp
        routing="path"
        path="/signup"
        signInUrl="/login"
        forceRedirectUrl="/dashboard"
        appearance={CLERK_DARK_APPEARANCE}
      />
    </AuthShell>
  );
}
