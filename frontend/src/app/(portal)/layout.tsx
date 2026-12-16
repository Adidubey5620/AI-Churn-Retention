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
      <div className="min-h-screen bg-[#09090b] text-zinc-50 flex items-center justify-center p-6">
        <div className="max-w-md w-full rounded-2xl border border-zinc-800/80 bg-[#0d0d10] p-6 space-y-4">
          <div className="font-mono text-[11px] uppercase tracking-wider text-zinc-400">
            Clerk Not Configured
          </div>
          <h1 className="text-base font-semibold text-zinc-100">
            Founder Portal authentication requires Clerk keys
          </h1>
          <p className="text-xs text-zinc-400 leading-relaxed">
            Set{" "}
            <code className="font-mono text-zinc-200">
              NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY
            </code>{" "}
            and <code className="font-mono text-zinc-200">CLERK_SECRET_KEY</code>{" "}
            in <code className="font-mono text-zinc-200">frontend/.env.local</code>{" "}
            to enable <code className="font-mono text-zinc-200">/login</code>,{" "}
            <code className="font-mono text-zinc-200">/signup</code>, and{" "}
            <code className="font-mono text-zinc-200">/dashboard</code>.
          </p>
          <Link
            href="/"
            className="inline-flex h-9 items-center rounded-md bg-zinc-50 px-4 text-xs font-medium text-zinc-950 hover:bg-zinc-200 transition-colors"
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
        className="min-h-screen bg-[#09090b] text-zinc-50"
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
        <div className="min-h-screen bg-[#09090b] text-zinc-400 flex items-center justify-center text-xs font-mono">
          Loading portal...
        </div>
      }
    >
      <PortalClerkBoundary>{children}</PortalClerkBoundary>
    </Suspense>
  );
}
