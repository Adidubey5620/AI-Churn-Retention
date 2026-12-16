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
            className="inline-flex items-center gap-2 text-sm font-semibold tracking-tight text-zinc-50"
          >
            <BrandMark />
            <span>Churn-Rescue</span>
          </Link>
          {onNavigate && (
            <button
              type="button"
              onClick={onNavigate}
              aria-label="Close navigation menu"
              className="lg:hidden rounded-md p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-100 transition-colors cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <div className="rounded-xl border border-zinc-800/80 bg-zinc-900/50 p-3 space-y-2">
          <div className="text-xs font-semibold text-zinc-100 truncate">
            {tenant.company_name}
          </div>
          <div className="flex items-center gap-1.5">
            <span className="inline-flex items-center rounded-md border border-zinc-800 bg-[#09090b] px-2 py-0.5 font-mono text-[10px] text-zinc-300">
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
                    ? "bg-zinc-900 text-zinc-50 border border-zinc-800/90"
                    : "text-zinc-400 border border-transparent hover:bg-zinc-900/50 hover:text-zinc-200"
                }`}
              >
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    active ? "text-zinc-100" : "text-zinc-500"
                  }`}
                />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      <div className="p-4 border-t border-zinc-800/80">
        <Link
          href="/dashboard/billing"
          {...(onNavigate ? { onClick: onNavigate } : {})}
          className="block rounded-xl border border-zinc-800/80 bg-zinc-900/40 p-3 space-y-2 hover:border-zinc-700/80 transition-colors"
        >
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-zinc-400">Stripe Connect</span>
            <span
              className={`inline-flex items-center gap-1.5 font-mono ${
                isConnected ? "text-emerald-400" : "text-amber-400"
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
            <span className="text-zinc-400">Platform Billing</span>
            <span
              className={`inline-flex items-center gap-1.5 font-mono ${
                isBillingActive ? "text-emerald-400" : "text-zinc-400"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isBillingActive ? "bg-emerald-400" : "bg-zinc-500"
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
      <div className="min-h-screen bg-[#09090b] text-zinc-50 flex flex-col">
        <header className="h-14 border-b border-zinc-800/80 bg-zinc-950/90 px-6 flex items-center justify-between">
          <div className="h-4 w-32 rounded bg-zinc-800 animate-pulse" />
          <div className="h-7 w-7 rounded-full bg-zinc-800 animate-pulse" />
        </header>
        <div className="flex-1 max-w-6xl w-full mx-auto px-6 py-10">
          <div className="max-w-xl mx-auto rounded-2xl border border-zinc-800/80 bg-zinc-900/50 p-6 space-y-3">
            <div className="h-4 w-40 rounded bg-zinc-800 animate-pulse" />
            <div className="h-3 w-full rounded bg-zinc-900 animate-pulse" />
            <div className="h-3 w-2/3 rounded bg-zinc-900 animate-pulse" />
          </div>
        </div>
      </div>
    );
  }

  if (errorMessage) {
    return (
      <div className="min-h-screen bg-[#09090b] text-zinc-50 flex flex-col">
        <header className="h-14 border-b border-zinc-800/80 bg-zinc-950/90 px-6 flex items-center justify-between">
          <Link
            href="/"
            className="inline-flex items-center gap-2 text-sm font-semibold tracking-tight text-zinc-50"
          >
            <BrandMark />
            <span>Churn-Rescue</span>
          </Link>
          <UserButton appearance={CLERK_DARK_APPEARANCE} />
        </header>
        <main className="flex-1 flex items-center justify-center px-6 py-12">
          <div className="max-w-md w-full rounded-2xl border border-zinc-800/80 bg-[#0d0d10] p-6 space-y-4">
            <div className="flex items-center gap-2 text-xs font-medium text-red-300">
              <AlertCircle className="h-4 w-4 text-red-400" />
              <span>Failed to verify workspace</span>
            </div>
            <p className="text-xs text-zinc-400 leading-relaxed">
              {errorMessage}
            </p>
            <button
              type="button"
              onClick={handleRetry}
              className="inline-flex items-center gap-1.5 h-9 rounded-md bg-zinc-50 px-3.5 text-xs font-medium text-zinc-950 hover:bg-zinc-200 transition-colors cursor-pointer"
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
      <div className="min-h-screen bg-[#09090b] text-zinc-50 flex flex-col">
        <header className="h-14 sticky top-0 z-40 border-b border-zinc-800/80 bg-zinc-950/90 backdrop-blur-md">
          <div className="max-w-6xl mx-auto px-6 h-full flex items-center justify-between">
            <Link
              href="/"
              className="inline-flex items-center gap-2 text-sm font-semibold tracking-tight text-zinc-50"
            >
              <BrandMark />
              <span>Churn-Rescue</span>
            </Link>
            <UserButton appearance={CLERK_DARK_APPEARANCE} />
          </div>
        </header>
        <main className="flex-1 flex items-center justify-center px-6 py-12">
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
      <div className="min-h-screen bg-[#09090b] text-zinc-50 antialiased flex">
        {/* Desktop fixed-width sidebar */}
        <aside className="hidden lg:block w-64 shrink-0 border-r border-zinc-800/80 bg-zinc-950 sticky top-0 h-screen">
          <SidebarContent tenant={contextValue.tenant} pathname={pathname} />
        </aside>

        {/* Mobile slide-over drawer */}
        {mobileMenuOpen && (
          <div className="fixed inset-0 z-50 lg:hidden flex">
            <div
              role="presentation"
              onClick={() => setMobileMenuOpen(false)}
              className="fixed inset-0 bg-black/70 backdrop-blur-xs"
            />
            <aside className="relative z-10 w-64 max-w-[80vw] h-full border-r border-zinc-800/80 bg-zinc-950">
              <SidebarContent
                tenant={contextValue.tenant}
                pathname={pathname}
                onNavigate={() => setMobileMenuOpen(false)}
              />
            </aside>
          </div>
        )}

        <div className="flex-1 min-w-0 flex flex-col">
          <header className="h-14 sticky top-0 z-30 border-b border-zinc-800/80 bg-[#09090b]/85 backdrop-blur-md">
            <div className="h-full px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-4">
              <div className="flex items-center gap-3 min-w-0">
                <button
                  type="button"
                  onClick={() => setMobileMenuOpen(true)}
                  aria-label="Open navigation menu"
                  className="lg:hidden rounded-md border border-zinc-800 bg-zinc-900/70 p-1.5 text-zinc-300 hover:bg-zinc-800 transition-colors cursor-pointer"
                >
                  <Menu className="h-4 w-4" />
                </button>
                <div className="min-w-0">
                  <h1 className="text-sm font-semibold tracking-tight text-zinc-50 truncate">
                    {routeMeta.title}
                  </h1>
                  <p className="hidden sm:block text-[11px] text-zinc-400 truncate">
                    {routeMeta.subtitle}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2.5 shrink-0">
                <span
                  className={`hidden md:inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[11px] ${
                    isConnected
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                      : "border-amber-500/30 bg-amber-500/10 text-amber-300"
                  }`}
                >
                  Connect: {isConnected ? "Connected" : "Action needed"}
                </span>
                <span
                  className={`hidden md:inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[11px] ${
                    isBillingActive
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                      : "border-zinc-800 bg-zinc-900/60 text-zinc-400"
                  }`}
                >
                  Billing: {isBillingActive ? "Active" : "Inactive"}
                </span>
                <UserButton appearance={CLERK_DARK_APPEARANCE} />
              </div>
            </div>
          </header>

          <main className="flex-1 px-4 sm:px-6 lg:px-8 py-6 sm:py-8 max-w-6xl w-full mx-auto">
            {children}
          </main>
        </div>
      </div>
    </PortalWorkspaceProvider>
  );
}
