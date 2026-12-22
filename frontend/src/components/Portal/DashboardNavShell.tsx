"use client";

import { UserButton } from "@clerk/nextjs";
import {
  AlertCircle,
  Code2,
  CreditCard,
  LayoutDashboard,
  Menu,
  RefreshCw,
  SlidersHorizontal,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { CLERK_DARK_APPEARANCE } from "@/lib/clerk-appearance";
import type { AuthMeResponse, TenantAuthSummary } from "@/lib/portal-types";
import { PortalWorkspaceProvider } from "./PortalWorkspaceContext";
import { WorkspaceOnboarding } from "./WorkspaceOnboarding";

export interface DashboardNavShellProps {
  children: React.ReactNode;
}

interface NavItemConfig {
  label: string;
  href: string;
  exact?: boolean;
  icon: React.ComponentType<{ className?: string }>;
}

interface RouteHeadingMeta {
  title: string;
  subtitle: string;
}

const NAV_ITEMS: readonly NavItemConfig[] = [
  {
    label: "Overview",
    href: "/dashboard",
    exact: true,
    icon: LayoutDashboard,
  },
  {
    label: "Offer Policies",
    href: "/dashboard/policies",
    icon: SlidersHorizontal,
  },
  {
    label: "Install & Keys",
    href: "/dashboard/install",
    icon: Code2,
  },
  {
    label: "Billing & Connect",
    href: "/dashboard/billing",
    icon: CreditCard,
  },
];

function getRouteHeadingMeta(pathname: string): RouteHeadingMeta {
  if (pathname.startsWith("/dashboard/policies")) {
    return {
      title: "Offer Policies",
      subtitle:
        "Control allowed retention offers, ceilings, and Lite plan routing.",
    };
  }
  if (pathname.startsWith("/dashboard/install")) {
    return {
      title: "Install & Keys",
      subtitle:
        "Embed script snippet, allowed origins, and API key / HMAC rotation.",
    };
  }
  if (pathname.startsWith("/dashboard/billing")) {
    return {
      title: "Billing & Connect",
      subtitle:
        "Stripe Connect onboarding, RaaS subscription status, and ledger.",
    };
  }
  return {
    title: "Overview",
    subtitle:
      "Live retention metrics, workspace readiness, and recent cancel sessions.",
  };
}

function isNavItemActive(pathname: string, item: NavItemConfig): boolean {
  if (item.exact) {
    return pathname === item.href;
  }
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}

function BrandMark(): React.JSX.Element {
  return (
    <svg
      aria-hidden="true"
      width="17"
      height="17"
      viewBox="0 0 18 18"
      fill="none"
      className="shrink-0 text-[#9BB8FF]"
    >
      <rect
        x="1.5"
        y="1.5"
        width="15"
        height="15"
        rx="4"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M5.5 9H12.5M9 5.5V12.5"
        stroke="#F8FAFC"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

interface SidebarContentProps {
  tenant: TenantAuthSummary;
  pathname: string;
  onNavigate?: () => void;
}

function SidebarContent({
  tenant,
  pathname,
  onNavigate,
}: SidebarContentProps): React.JSX.Element {
  const isConnected = tenant.stripe_connect_status === "CONNECTED";
  const isBillingActive = tenant.billing_status === "ACTIVE";

  return (
    <div className="flex h-full flex-col justify-between">
      <div className="space-y-6 p-4">
        <div className="flex items-center justify-between px-1">
          <Link
            href="/"
            className="inline-flex items-center gap-2.5 text-sm font-medium tracking-tight text-[#F8FAFC]"
          >
            <BrandMark />
            <span>Churn-Rescue</span>
          </Link>
          {onNavigate && (
            <button
              type="button"
              onClick={onNavigate}
              aria-label="Close navigation menu"
              className="lg:hidden rounded-lg p-1.5 text-[#8B95B0] hover:bg-white/[0.06] hover:text-[#F8FAFC] transition-colors cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <div className="rounded-xl border border-white/[0.08] bg-[#090F22]/85 p-3 space-y-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
          <div className="text-xs font-medium text-[#F8FAFC] truncate">
            {tenant.company_name}
          </div>
          <div className="flex items-center gap-1.5">
            <span className="inline-flex items-center rounded-md border border-white/[0.08] bg-[#050814] px-2 py-0.5 font-mono text-[10px] text-[#9BB8FF]">
              {tenant.api_key_prefix
                ? `${tenant.api_key_prefix}...`
                : "No key"}
            </span>
          </div>
        </div>

        <nav aria-label="Dashboard navigation" className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const active = isNavItemActive(pathname, item);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                {...(onNavigate ? { onClick: onNavigate } : {})}
                aria-current={active ? "page" : undefined}
                className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-xs font-medium transition-colors ${
                  active
                    ? "bg-gradient-to-r from-[#17318A]/55 to-[#0F1E54]/25 border border-[#3B66FF]/45 text-white shadow-[inset_0_1px_0_rgba(126,166,255,0.22)]"
                    : "text-[#8B95B0] border border-transparent hover:text-white hover:bg-white/[0.04]"
                }`}
              >
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    active ? "text-[#9BB8FF]" : "text-[#8B95B0]"
                  }`}
                />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      <div className="p-4 pb-12 lg:pb-6 border-t border-white/[0.07]">
        <Link
          href="/dashboard/billing"
          {...(onNavigate ? { onClick: onNavigate } : {})}
          className="block rounded-xl border border-white/[0.08] bg-[#090F22]/80 p-3 space-y-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] transition-all duration-150 hover:border-[#3B66FF]/50 hover:bg-[#0D1530]/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#3B66FF]/70 cursor-pointer"
        >
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-[#8B95B0]">Stripe Connect</span>
            <span
              className={`inline-flex items-center gap-1.5 font-mono ${
                isConnected ? "text-emerald-300" : "text-amber-300"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isConnected ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
              {isConnected ? "Connected" : "Action needed"}
            </span>
          </div>
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-[#8B95B0]">Platform Billing</span>
            <span
              className={`inline-flex items-center gap-1.5 font-mono ${
                isBillingActive ? "text-[#9BB8FF]" : "text-[#8B95B0]"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isBillingActive ? "bg-[#7EA6FF]" : "bg-[#8B95B0]/60"
                }`}
              />
              {isBillingActive ? "Active" : "Inactive"}
            </span>
          </div>
        </Link>
      </div>
    </div>
  );
}

export function DashboardNavShell({
  children,
}: DashboardNavShellProps): React.JSX.Element {
  const pathname = usePathname();
  const [authState, setAuthState] = useState<AuthMeResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState<boolean>(false);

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

  const refreshWorkspace = useCallback(async (): Promise<void> => {
    const { data, error } = await fetchAuthState();
    if (error) {
      setErrorMessage(error);
      return;
    }
    setAuthState(data);
    setErrorMessage(null);
  }, [fetchAuthState]);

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

  const contextValue = useMemo(() => {
    if (!authState || !authState.provisioned || !tenant || !founder) {
      return null;
    }
    return {
      authMe: authState,
      founder,
      tenant,
      refreshWorkspace,
    };
  }, [authState, founder, refreshWorkspace, tenant]);

  if (isLoading) {
    return (
      <div className="min-h-screen bg-[#03040A] text-[#F8FAFC] flex flex-col">
        <header className="h-14 border-b border-white/[0.06] bg-[#03040A]/80 backdrop-blur-md px-6 flex items-center justify-between">
          <div className="h-4 w-32 rounded bg-white/[0.08] animate-pulse" />
          <div className="h-7 w-7 rounded-full bg-white/[0.08] animate-pulse" />
        </header>
        <div className="flex-1 max-w-6xl w-full mx-auto px-6 py-10">
          <div className="max-w-xl mx-auto rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-6 space-y-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
            <div className="h-4 w-40 rounded bg-white/[0.08] animate-pulse" />
            <div className="h-3 w-full rounded bg-white/[0.05] animate-pulse" />
            <div className="h-3 w-2/3 rounded bg-white/[0.05] animate-pulse" />
          </div>
        </div>
      </div>
    );
  }

  if (errorMessage) {
    return (
      <div className="min-h-screen bg-[#03040A] text-[#F8FAFC] flex flex-col">
        <header className="h-14 border-b border-white/[0.06] bg-[#03040A]/80 backdrop-blur-md px-6 flex items-center justify-between">
          <Link
            href="/"
            className="inline-flex items-center gap-2 text-sm font-medium tracking-tight text-[#F8FAFC]"
          >
            <BrandMark />
            <span>Churn-Rescue</span>
          </Link>
          <UserButton appearance={CLERK_DARK_APPEARANCE} />
        </header>
        <main className="flex-1 flex items-center justify-center px-6 py-12">
          <div className="max-w-md w-full rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-6 space-y-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
            <div className="flex items-center gap-2 text-xs font-medium text-red-300">
              <AlertCircle className="h-4 w-4 text-red-400" />
              <span>Failed to verify workspace</span>
            </div>
            <p className="text-xs text-[#8B95B0] leading-relaxed">
              {errorMessage}
            </p>
            <button
              type="button"
              onClick={handleRetry}
              className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-white px-3.5 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Retry</span>
            </button>
          </div>
        </main>
      </div>
    );
  }

  if (!contextValue) {
    return (
      <div className="relative min-h-screen bg-[#03040A] text-[#F8FAFC] flex flex-col overflow-hidden">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-0 h-[340px] bg-[radial-gradient(ellipse_60%_45%_at_50%_-10%,rgba(29,58,230,0.22),transparent_72%)]"
        />
        <header className="h-14 sticky top-0 z-40 border-b border-white/[0.06] bg-[#03040A]/80 backdrop-blur-md">
          <div className="max-w-6xl mx-auto px-6 h-full flex items-center justify-between">
            <Link
              href="/"
              className="inline-flex items-center gap-2 text-sm font-medium tracking-tight text-[#F8FAFC]"
            >
              <BrandMark />
              <span>Churn-Rescue</span>
            </Link>
            <UserButton appearance={CLERK_DARK_APPEARANCE} />
          </div>
        </header>
        <main className="relative flex-1 flex items-center justify-center px-6 py-12">
          <WorkspaceOnboarding
            onComplete={(created) => setAuthState(created)}
          />
        </main>
      </div>
    );
  }

  const routeMeta = getRouteHeadingMeta(pathname);
  const isConnected = contextValue.tenant.stripe_connect_status === "CONNECTED";
  const isBillingActive = contextValue.tenant.billing_status === "ACTIVE";

  return (
    <PortalWorkspaceProvider value={contextValue}>
      <div className="min-h-screen bg-[#03040A] text-[#F8FAFC] antialiased flex">
        {/* Desktop fixed-width sidebar */}
        <aside className="hidden lg:block w-64 shrink-0 border-r border-white/[0.07] bg-[#050814]/95 sticky top-0 h-screen">
          <SidebarContent tenant={contextValue.tenant} pathname={pathname} />
        </aside>

        {/* Mobile slide-over drawer */}
        {mobileMenuOpen && (
          <div className="fixed inset-0 z-50 lg:hidden flex">
            <div
              role="presentation"
              onClick={() => setMobileMenuOpen(false)}
              className="fixed inset-0 bg-black/75 backdrop-blur-xs"
            />
            <aside className="relative z-10 w-64 max-w-[80vw] h-full border-r border-white/[0.07] bg-[#050814]">
              <SidebarContent
                tenant={contextValue.tenant}
                pathname={pathname}
                onNavigate={() => setMobileMenuOpen(false)}
              />
            </aside>
          </div>
        )}

        <div className="relative flex-1 min-w-0 flex flex-col">
          {/* Subtle non-distracting cobalt top-edge ambience */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 top-0 h-[260px] bg-[radial-gradient(ellipse_65%_50%_at_55%_-12%,rgba(29,58,230,0.16),transparent_72%)]"
          />

          <header className="h-14 sticky top-0 z-30 border-b border-white/[0.06] bg-[#03040A]/80 backdrop-blur-md">
            <div className="h-full px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-4">
              <div className="flex items-center gap-3 min-w-0">
                <button
                  type="button"
                  onClick={() => setMobileMenuOpen(true)}
                  aria-label="Open navigation menu"
                  className="lg:hidden rounded-lg border border-white/10 bg-white/[0.04] p-1.5 text-slate-200 hover:bg-white/[0.08] transition-colors cursor-pointer"
                >
                  <Menu className="h-4 w-4" />
                </button>
                <div className="min-w-0">
                  <h1 className="text-sm font-medium tracking-[-0.02em] text-[#F8FAFC] truncate">
                    {routeMeta.title}
                  </h1>
                  <p className="hidden sm:block text-[11px] text-[#8B95B0] truncate">
                    {routeMeta.subtitle}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2.5 shrink-0">
                <Link
                  href="/dashboard/billing"
                  className={`hidden md:inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-mono text-[11px] transition-all duration-150 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#3B66FF]/70 ${
                    isConnected
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:border-emerald-400/60 hover:bg-emerald-500/20"
                      : "border-amber-500/30 bg-amber-500/10 text-amber-300 hover:border-amber-400/50 hover:bg-amber-500/20"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      isConnected ? "bg-emerald-400" : "bg-amber-400"
                    }`}
                  />
                  Connect: {isConnected ? "Connected" : "Action needed"}
                </Link>
                <Link
                  href="/dashboard/billing"
                  className={`hidden md:inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-mono text-[11px] transition-all duration-150 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#3B66FF]/70 ${
                    isBillingActive
                      ? "border-[#4C78FF]/35 bg-[#1B348A]/40 text-[#9BB8FF] hover:border-[#3B66FF]/60 hover:bg-[#1B348A]/60"
                      : "border-white/[0.10] bg-white/[0.04] text-[#8B95B0] hover:border-[#3B66FF]/50 hover:bg-white/[0.08] hover:text-slate-100"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      isBillingActive ? "bg-[#7EA6FF]" : "bg-[#8B95B0]/60"
                    }`}
                  />
                  Billing: {isBillingActive ? "Active" : "Inactive"}
                </Link>
                <UserButton appearance={CLERK_DARK_APPEARANCE} />
              </div>
            </div>
          </header>

          <main className="relative flex-1 px-4 sm:px-6 lg:px-8 py-6 sm:py-8 max-w-6xl w-full mx-auto">
            {children}
          </main>
        </div>
      </div>
    </PortalWorkspaceProvider>
  );
}
