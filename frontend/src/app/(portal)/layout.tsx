import { ClerkProvider } from "@clerk/nextjs";
import Link from "next/link";
import { connection } from "next/server";
import React, { Suspense } from "react";
import { CLERK_DARK_APPEARANCE } from "@/lib/clerk-appearance";

export interface PortalLayoutProps {
  children: React.ReactNode;
}

async function PortalClerkBoundary({
  children,
}: PortalLayoutProps): Promise<React.JSX.Element> {
  await connection();
  const publishableKey =
    process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY?.trim() || "";

  if (!publishableKey) {
    return (
      <div className="min-h-screen bg-[#03040A] text-[#F8FAFC] flex items-center justify-center p-6">
        <div className="max-w-md w-full rounded-2xl border border-white/[0.08] bg-[#080C1B]/90 p-6 space-y-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
          <div className="font-mono text-[11px] uppercase tracking-wider text-[#9BB8FF]">
            Clerk Not Configured
          </div>
          <h1 className="text-base font-medium text-[#F8FAFC]">
            Founder Portal authentication requires Clerk keys
          </h1>
          <p className="text-xs text-[#8B95B0] leading-relaxed">
            Set{" "}
            <code className="font-mono text-[#F8FAFC]">
              NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY
            </code>{" "}
            and <code className="font-mono text-[#F8FAFC]">CLERK_SECRET_KEY</code>{" "}
            in <code className="font-mono text-[#F8FAFC]">frontend/.env.local</code>{" "}
            to enable <code className="font-mono text-[#F8FAFC]">/login</code>,{" "}
            <code className="font-mono text-[#F8FAFC]">/signup</code>, and{" "}
            <code className="font-mono text-[#F8FAFC]">/dashboard</code>.
          </p>
          <Link
            href="/"
            className="inline-flex h-9 items-center rounded-lg bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors"
          >
            ← Back to Churn-Rescue
          </Link>
        </div>
      </div>
    );
  }

  return (
    <ClerkProvider
      publishableKey={publishableKey}
      signInUrl="/login"
      signUpUrl="/signup"
      signInFallbackRedirectUrl="/dashboard"
      signUpFallbackRedirectUrl="/dashboard"
      appearance={CLERK_DARK_APPEARANCE}
    >
      <div
        style={{ colorScheme: "dark" }}
        className="min-h-screen bg-[#03040A] text-[#F8FAFC]"
      >
        {children}
      </div>
    </ClerkProvider>
  );
}

export default function PortalLayout({
  children,
}: PortalLayoutProps): React.JSX.Element {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-[#03040A] text-[#8B95B0] flex items-center justify-center text-xs font-mono">
          Loading portal...
        </div>
      }
    >
      <PortalClerkBoundary>{children}</PortalClerkBoundary>
    </Suspense>
  );
}
