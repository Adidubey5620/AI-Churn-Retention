"use client";

import { UserButton } from "@clerk/nextjs";
import { AlertCircle, CheckCircle2, RefreshCw } from "lucide-react";
import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { CLERK_DARK_APPEARANCE } from "@/lib/clerk-appearance";
import type { AuthMeResponse } from "@/lib/portal-types";
import { WorkspaceOnboarding } from "./WorkspaceOnboarding";

export function DashboardShellClient(): React.JSX.Element {
  const [authState, setAuthState] = useState<AuthMeResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchAuthState = useCallback(async (): Promise<{
    data: AuthMeResponse | null;
    error: string | null;
  }> => {
    try {
      const res = await fetch("/api/portal/me", {
        method: "GET",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        const detail =
          typeof payload === "object" &&
          payload !== null &&
          typeof (payload as Record<string, unknown>).detail === "string"
            ? ((payload as Record<string, unknown>).detail as string)
            : "Unable to load workspace session.";
        return { data: null, error: detail };
      }
      return { data: payload as AuthMeResponse, error: null };
    } catch {
      return {
        data: null,
        error: "Unable to reach the portal BFF endpoint.",
      };
    }
  }, []);

  useEffect(() => {
    let active = true;
    void fetchAuthState().then(({ data, error }) => {
      if (!active) {
        return;
      }
      setAuthState(data);
      setErrorMessage(error);
      setIsLoading(false);
    });
    return () => {
      active = false;
    };
  }, [fetchAuthState]);

  const handleRetry = useCallback(() => {
    setIsLoading(true);
    setErrorMessage(null);
    void fetchAuthState().then(({ data, error }) => {
      setAuthState(data);
      setErrorMessage(error);
      setIsLoading(false);
    });
  }, [fetchAuthState]);

  const tenant = authState?.tenant ?? null;
  const founder = authState?.founder ?? null;

  return (
    <div className="relative min-h-screen bg-[#09090b] text-zinc-50 antialiased flex flex-col">
      <header className="h-14 sticky top-0 z-40 bg-zinc-950/80 backdrop-blur-md border-b border-zinc-800/60">
        <div className="max-w-6xl mx-auto px-6 h-full flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <Link
              href="/"
              className="inline-flex items-center gap-2 text-sm font-semibold tracking-tight text-zinc-50 shrink-0"
            >
              <svg
                aria-hidden="true"
                width="16"
                height="16"
                viewBox="0 0 18 18"
                fill="none"
                className="shrink-0 text-zinc-100"
              >
                <rect
                  x="1.5"
                  y="1.5"
                  width="15"
                  height="15"
                  rx="3.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                />
                <path
                  d="M5.5 9H12.5M9 5.5V12.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                />
              </svg>
              <span>Churn-Rescue</span>
            </Link>

            {tenant && (
              <>
                <span className="text-zinc-700">/</span>
                <span className="text-xs font-medium text-zinc-300 truncate">
                  {tenant.company_name}
                </span>
              </>
            )}
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <UserButton appearance={CLERK_DARK_APPEARANCE} />
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-6xl w-full mx-auto px-6 py-10">
        {isLoading ? (
          <div className="max-w-xl mx-auto rounded-2xl border border-zinc-800/80 bg-[#0d0d10] p-6 space-y-3">
            <div className="h-4 w-36 rounded bg-zinc-800 animate-pulse" />
            <div className="h-3 w-full rounded bg-zinc-900 animate-pulse" />
            <div className="h-3 w-2/3 rounded bg-zinc-900 animate-pulse" />
          </div>
        ) : errorMessage ? (
          <div className="max-w-md mx-auto rounded-2xl border border-zinc-800/80 bg-[#0d0d10] p-6 space-y-4">
            <div className="flex items-center gap-2 text-xs font-medium text-red-300">
              <AlertCircle className="h-4 w-4 text-red-400" />
              <span>Failed to verify workspace</span>
            </div>
            <p className="text-xs text-zinc-400">{errorMessage}</p>
            <button
              type="button"
              onClick={handleRetry}
              className="inline-flex items-center gap-1.5 h-9 rounded-md bg-zinc-50 px-3.5 text-xs font-medium text-zinc-950 hover:bg-zinc-200 transition-colors cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Retry</span>
            </button>
          </div>
        ) : !authState?.provisioned || !tenant ? (
          <WorkspaceOnboarding onComplete={(created) => setAuthState(created)} />
        ) : (
          <div className="space-y-6">
            <div className="rounded-2xl border border-zinc-800/80 bg-zinc-900/40 p-6 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
              <div className="space-y-1.5">
                <div className="inline-flex items-center gap-1.5 font-mono text-[11px] text-emerald-400">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  <span>Workspace Provisioned</span>
                </div>
                <h1 className="text-xl font-semibold tracking-tight text-zinc-50">
                  {tenant.company_name}
                </h1>
                {founder && (
                  <p className="text-xs text-zinc-400">
                    Signed in as {founder.email} ({founder.role})
                  </p>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-md border border-zinc-800 bg-[#0c0c0e] px-2.5 py-1 font-mono text-[11px] text-zinc-300">
                  Key: {tenant.api_key_prefix ?? "unassigned"}...
                </span>
                <span className="rounded-md border border-zinc-800 bg-[#0c0c0e] px-2.5 py-1 font-mono text-[11px] text-zinc-300">
                  HMAC: {tenant.signing_secret_prefix ?? "unassigned"}...
                </span>
                <span className="rounded-md border border-zinc-800 bg-[#0c0c0e] px-2.5 py-1 font-mono text-[11px] text-zinc-400">
                  Connect: {tenant.stripe_connect_status}
                </span>
                <span className="rounded-md border border-zinc-800 bg-[#0c0c0e] px-2.5 py-1 font-mono text-[11px] text-zinc-400">
                  Billing: {tenant.billing_status}
                </span>
              </div>
            </div>

            <div className="rounded-2xl border border-dashed border-zinc-800/80 bg-[#0c0c0e] p-8 text-center space-y-2">
              <div className="font-mono text-[11px] uppercase tracking-wider text-zinc-500">
                Founder Dashboard Ready
              </div>
              <p className="text-xs text-zinc-400 max-w-md mx-auto leading-relaxed">
                Clerk authentication, BFF token relay, and atomic workspace
                provisioning are active. Dashboard overview metrics, offer
                policies, install controls, and billing views will mount here in
                Steps 5.9–5.12.
              </p>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
