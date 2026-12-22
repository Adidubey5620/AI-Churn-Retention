"use client";

import {
  Activity,
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Circle,
  Code2,
  DollarSign,
  Percent,
  Receipt,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import type {
  PortalOverviewResponse,
  RecentSessionItem,
} from "@/lib/portal-types";
import { usePortalWorkspace } from "./PortalWorkspaceContext";

function formatUsdFromCents(cents: number): string {
  const dollars = cents / 100;
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(dollars);
}

function formatUtcTimestamp(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso;
  }
  const yyyy = parsed.getUTCFullYear();
  const mm = String(parsed.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(parsed.getUTCDate()).padStart(2, "0");
  const hh = String(parsed.getUTCHours()).padStart(2, "0");
  const min = String(parsed.getUTCMinutes()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd} ${hh}:${min} UTC`;
}

function extractApiErrorDetail(payload: unknown): string {
  if (typeof payload === "object" && payload !== null) {
    const record = payload as Record<string, unknown>;
    if (typeof record.detail === "string" && record.detail.trim()) {
      return record.detail;
    }
  }
  return "Unable to load workspace overview metrics.";
}

interface BadgeStyle {
  label: string;
  className: string;
}

function getOutcomeBadge(session: RecentSessionItem): BadgeStyle {
  switch (session.outcome) {
    case "PAUSED":
      return {
        label: "Paused",
        className:
          "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
      };
    case "DISCOUNTED":
      return {
        label: "Discounted",
        className:
          "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
      };
    case "DOWNGRADED":
      return {
        label: "Downsell",
        className:
          "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
      };
    case "TRIAL_EXTENDED":
      return {
        label: "Trial Extended",
        className:
          "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
      };
    case "CANCELLED":
      return {
        label: "Cancelled",
        className: "border-white/10 bg-white/[0.04] text-[#8B95B0]",
      };
    case "STRIPE_ERROR":
      return {
        label: "Stripe Error",
        className: "border-red-500/30 bg-red-500/10 text-red-300",
      };
    default:
      break;
  }

  switch (session.intent) {
    case "OFFER_PAUSE":
      return {
        label: "Offer: Pause",
        className: "border-[#4C78FF]/30 bg-[#1B348A]/35 text-[#9BB8FF]",
      };
    case "OFFER_DISCOUNT":
      return {
        label: "Offer: Discount",
        className: "border-[#4C78FF]/30 bg-[#1B348A]/35 text-[#9BB8FF]",
      };
    case "OFFER_DOWNSELL":
      return {
        label: "Offer: Downsell",
        className: "border-[#4C78FF]/30 bg-[#1B348A]/35 text-[#9BB8FF]",
      };
    case "OFFER_TRIAL_EXTENSION":
      return {
        label: "Offer: Trial Ext",
        className: "border-[#4C78FF]/30 bg-[#1B348A]/35 text-[#9BB8FF]",
      };
    case "PROCESS_CANCEL":
      return {
        label: "Intent: Cancel",
        className: "border-white/10 bg-white/[0.04] text-[#8B95B0]",
      };
    default:
      return {
        label: "Awaiting Reply",
        className: "border-white/[0.08] bg-[#050814] text-[#8B95B0]",
      };
  }
}

function getSessionStatusBadge(statusValue: string): BadgeStyle {
  switch (statusValue) {
    case "COMPLETED":
      return {
        label: "Completed",
        className: "border-white/[0.10] bg-white/[0.05] text-slate-200",
      };
    case "ACTIVE":
      return {
        label: "Active",
        className: "border-amber-500/30 bg-amber-500/10 text-amber-300",
      };
    case "EXPIRED":
      return {
        label: "Expired",
        className: "border-white/[0.08] bg-[#050814] text-[#8B95B0]",
      };
    default:
      return {
        label: statusValue,
        className: "border-white/[0.08] bg-[#050814] text-[#8B95B0]",
      };
  }
}

interface ChecklistStep {
  title: string;
  description: string;
  done: boolean;
  href?: string;
}

function OverviewSkeleton(): React.JSX.Element {
  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 space-y-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
        <div className="h-4 w-44 rounded bg-white/[0.08] animate-pulse" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {[0, 1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="h-20 rounded-xl border border-white/[0.08] bg-[#050814]/80 animate-pulse"
            />
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        {[0, 1, 2, 3].map((idx) => (
          <div
            key={idx}
            className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 space-y-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]"
          >
            <div className="h-3 w-24 rounded bg-white/[0.08] animate-pulse" />
            <div className="h-7 w-28 rounded bg-white/[0.08] animate-pulse" />
            <div className="h-3 w-36 rounded bg-white/[0.05] animate-pulse" />
          </div>
        ))}
      </div>

      <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-6 space-y-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
        <div className="h-4 w-40 rounded bg-white/[0.08] animate-pulse" />
        <div className="h-10 w-full rounded bg-[#050814]/80 animate-pulse" />
        <div className="h-10 w-full rounded bg-[#050814]/80 animate-pulse" />
      </div>
    </div>
  );
}

export function OverviewDashboard(): React.JSX.Element {
  const { tenant } = usePortalWorkspace();
  const [overview, setOverview] = useState<PortalOverviewResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchOverview = useCallback(async (): Promise<{
    data: PortalOverviewResponse | null;
    error: string | null;
  }> => {
    try {
      const res = await fetch("/api/portal/overview", {
        method: "GET",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        return { data: null, error: extractApiErrorDetail(payload) };
      }
      return { data: payload as PortalOverviewResponse, error: null };
    } catch {
      return {
        data: null,
        error: "Network error while loading workspace overview.",
      };
    }
  }, []);

  useEffect(() => {
    let active = true;
    void fetchOverview().then(({ data, error }) => {
      if (!active) {
        return;
      }
      setOverview(data);
      setErrorMessage(error);
      setIsLoading(false);
    });
    return () => {
      active = false;
    };
  }, [fetchOverview]);

  const handleRefresh = useCallback(() => {
    if (overview) {
      setIsRefreshing(true);
    } else {
      setIsLoading(true);
    }
    setErrorMessage(null);
    void fetchOverview().then(({ data, error }) => {
      if (data) {
        setOverview(data);
      }
      setErrorMessage(error);
      setIsLoading(false);
      setIsRefreshing(false);
    });
  }, [fetchOverview, overview]);

  if (isLoading) {
    return <OverviewSkeleton />;
  }

  if (errorMessage && !overview) {
    return (
      <div className="rounded-xl border border-red-500/30 bg-red-950/25 p-6 space-y-4">
        <div className="flex items-center gap-2 text-xs font-medium text-red-300">
          <AlertCircle className="h-4 w-4 text-red-400 shrink-0" />
          <span>Unable to load workspace overview</span>
        </div>
        <p className="text-xs text-[#8B95B0] leading-relaxed">{errorMessage}</p>
        <button
          type="button"
          onClick={handleRefresh}
          className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-white px-3.5 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  if (!overview) {
    return <OverviewSkeleton />;
  }

  const isLiveAndReady =
    overview.onboarding.stripe_connected && overview.onboarding.billing_active;

  const checklistSteps: readonly ChecklistStep[] = [
    {
      title: "Workspace provisioned",
      description: `${tenant.company_name} created with API & HMAC keys.`,
      done: overview.onboarding.workspace_created,
    },
    {
      title: "Connect Stripe account",
      description: "Authorize OAuth execution on customer subscriptions.",
      done: overview.onboarding.stripe_connected,
      href: "/dashboard/billing",
    },
    {
      title: "Activate RaaS billing",
      description: "Enable 10% performance commission billing.",
      done: overview.onboarding.billing_active,
      href: "/dashboard/billing",
    },
    {
      title: "Install embed & HMAC signing",
      description: overview.onboarding.origin_configured
        ? overview.onboarding.first_session_seen
          ? "Origin verified and cancel traffic active."
          : "Allowed origin saved. Ready for first cancel event."
        : "Add your app origin and embed snippet.",
      done: overview.onboarding.origin_configured,
      href: "/dashboard/install",
    },
  ];

  const completedChecklistCount = checklistSteps.filter((s) => s.done).length;

  return (
    <div className="space-y-6">
      {errorMessage && (
        <div className="rounded-xl border border-red-500/30 bg-red-950/25 px-4 py-3 flex items-center justify-between gap-4">
          <div className="flex items-center gap-2 text-xs text-red-300">
            <AlertCircle className="h-4 w-4 text-red-400 shrink-0" />
            <span>{errorMessage}</span>
          </div>
          <button
            type="button"
            onClick={handleRefresh}
            className="text-xs font-medium text-[#F8FAFC] underline hover:text-slate-300 cursor-pointer shrink-0"
          >
            Retry
          </button>
        </div>
      )}

      {/* Launch Setup Checklist or Live & Ready Status */}
      {isLiveAndReady ? (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/15 px-2.5 py-0.5 font-mono text-[11px] font-medium text-emerald-300">
              <ShieldCheck className="h-3.5 w-3.5" />
              Live &amp; Ready
            </span>
            <span className="text-xs text-slate-200">
              Stripe Connect and platform billing are active for{" "}
              <span className="font-medium text-white">
                {tenant.company_name}
              </span>
              .
            </span>
          </div>

          <div className="flex items-center gap-3">
            {!overview.onboarding.origin_configured && (
              <Link
                href="/dashboard/install"
                className="inline-flex items-center gap-1 text-xs font-medium text-[#9BB8FF] hover:text-white transition-colors"
              >
                <span>Configure embed origin</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            )}
            <button
              type="button"
              onClick={handleRefresh}
              disabled={isRefreshing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
            >
              <RefreshCw
                className={`h-3 w-3 ${isRefreshing ? "animate-spin" : ""}`}
              />
              <span>Refresh</span>
            </button>
          </div>
        </div>
      ) : (
        <section className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 space-y-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-medium tracking-[-0.01em] text-[#F8FAFC]">
                Launch Checklist
              </h2>
              <p className="text-xs text-[#8B95B0] mt-0.5">
                Complete Stripe Connect and billing setup to go live on{" "}
                {tenant.company_name}.
              </p>
            </div>
            <div className="flex items-center gap-2.5">
              <span className="rounded-md border border-[#4C78FF]/35 bg-[#1B348A]/40 px-2.5 py-1 font-mono text-[11px] text-[#9BB8FF] tabular-nums">
                {completedChecklistCount}/{checklistSteps.length} Complete
              </span>
              <button
                type="button"
                onClick={handleRefresh}
                disabled={isRefreshing}
                aria-label="Refresh overview metrics"
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
              >
                <RefreshCw
                  className={`h-3 w-3 ${isRefreshing ? "animate-spin" : ""}`}
                />
                <span>Refresh</span>
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
            {checklistSteps.map((step, index) => {
              const cardContent = (
                <div className="flex items-start justify-between gap-2.5 h-full">
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2">
                      {step.done ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
                      ) : (
                        <Circle className="h-4 w-4 text-[#8B95B0]/60 shrink-0" />
                      )}
                      <span className="text-xs font-medium text-[#F8FAFC] truncate">
                        {index + 1}. {step.title}
                      </span>
                    </div>
                    <p className="text-[11px] text-[#8B95B0] leading-relaxed pl-6">
                      {step.description}
                    </p>
                  </div>
                  {step.href && !step.done && (
                    <ArrowRight className="h-3.5 w-3.5 text-[#9BB8FF] shrink-0 mt-0.5" />
                  )}
                </div>
              );

              if (step.href) {
                return (
                  <Link
                    key={step.title}
                    href={step.href}
                    className={`rounded-xl border p-3.5 transition-colors ${
                      step.done
                        ? "border-white/[0.08] bg-[#050814]/75 hover:border-[#3B66FF]/40"
                        : "border-white/[0.08] bg-[#090F22]/75 hover:border-[#3B66FF]/40 hover:bg-[#0D1530]/80"
                    }`}
                  >
                    {cardContent}
                  </Link>
                );
              }

              return (
                <div
                  key={step.title}
                  className="rounded-xl border border-white/[0.08] bg-[#050814]/75 p-3.5"
                >
                  {cardContent}
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* 4 Primary KPI Cards */}
      <section
        aria-label="Key retention metrics"
        className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4"
      >
        <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 space-y-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] hover:border-[#3B66FF]/40 hover:bg-[#0D1530]/80 transition-colors">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[#8B95B0]">
              Revenue Saved
            </span>
            <DollarSign className="h-4 w-4 text-[#7EA6FF]" />
          </div>
          <div className="text-2xl font-medium tracking-tight text-[#F8FAFC] tabular-nums">
            {formatUsdFromCents(overview.total_retained_revenue_cents)}
          </div>
          <div className="text-[11px] text-[#8B95B0] tabular-nums">
            {overview.active_attributions} active attribution
            {overview.active_attributions === 1 ? "" : "s"} tracked
          </div>
        </div>

        <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 space-y-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] hover:border-[#3B66FF]/40 hover:bg-[#0D1530]/80 transition-colors">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[#8B95B0]">
              Save Rate
            </span>
            <Percent className="h-4 w-4 text-[#7EA6FF]" />
          </div>
          <div className="text-2xl font-medium tracking-tight text-[#F8FAFC] tabular-nums">
            {overview.save_rate_percent.toFixed(1)}%
          </div>
          <div className="text-[11px] text-[#8B95B0] tabular-nums">
            {overview.saved_sessions} saved · {overview.cancelled_sessions}{" "}
            cancelled
          </div>
        </div>

        <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 space-y-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] hover:border-[#3B66FF]/40 hover:bg-[#0D1530]/80 transition-colors">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[#8B95B0]">
              Rescue Sessions
            </span>
            <Activity className="h-4 w-4 text-[#7EA6FF]" />
          </div>
          <div className="text-2xl font-medium tracking-tight text-[#F8FAFC] tabular-nums">
            {overview.total_sessions.toLocaleString("en-US")}
          </div>
          <div className="text-[11px] text-[#8B95B0] tabular-nums">
            {overview.completed_sessions} completed · {overview.saved_sessions}{" "}
            saved
          </div>
        </div>

        <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 space-y-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] hover:border-[#3B66FF]/40 hover:bg-[#0D1530]/80 transition-colors">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[#8B95B0]">
              Commission Summary
            </span>
            <Receipt className="h-4 w-4 text-[#7EA6FF]" />
          </div>
          <div className="text-2xl font-medium tracking-tight text-[#F8FAFC] tabular-nums">
            {formatUsdFromCents(overview.total_commission_due_cents)}
          </div>
          <div className="text-[11px] text-[#8B95B0] tabular-nums">
            10% RaaS fee accrued across ledger
          </div>
        </div>
      </section>

      {/* Recent Rescue Sessions Panel */}
      <section className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 overflow-hidden shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
        <div className="px-5 py-4 border-b border-white/[0.07] flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-medium tracking-[-0.01em] text-[#F8FAFC]">
              Recent Rescue Sessions
            </h2>
            <p className="text-xs text-[#8B95B0] mt-0.5">
              Latest subscriber cancellation flows intercepted for{" "}
              {tenant.company_name}.
            </p>
          </div>
          <span className="rounded-md border border-white/[0.08] bg-[#050814] px-2.5 py-1 font-mono text-[11px] text-[#8B95B0] tabular-nums">
            Showing {overview.recent_sessions.length} recent
          </span>
        </div>

        {overview.recent_sessions.length === 0 ? (
          <div className="p-8 sm:p-10 text-center space-y-4">
            <div className="mx-auto h-10 w-10 rounded-xl border border-[#4C78FF]/30 bg-[#1B348A]/35 flex items-center justify-center text-[#9BB8FF]">
              <Code2 className="h-5 w-5" />
            </div>
            <div className="space-y-1.5 max-w-md mx-auto">
              <h3 className="text-sm font-medium text-[#F8FAFC]">
                No rescue sessions recorded yet
              </h3>
              <p className="text-xs text-[#8B95B0] leading-relaxed">
                Install the embed script on your billing cancellation button to
                start intercepting cancel clicks and tracking retained revenue.
              </p>
            </div>
            <div>
              <Link
                href="/dashboard/install"
                className="inline-flex h-9 items-center gap-2 rounded-lg bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors"
              >
                <Code2 className="h-3.5 w-3.5" />
                <span>Install Embed Snippet</span>
              </Link>
            </div>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-white/[0.07] bg-[#050814]/80 font-mono text-[11px] uppercase tracking-wider text-[#8B95B0]">
                  <th className="py-3 px-5 font-medium">Customer</th>
                  <th className="py-3 px-4 font-medium">Plan Tier</th>
                  <th className="py-3 px-4 font-medium">Outcome / Intent</th>
                  <th className="py-3 px-4 font-medium">Status</th>
                  <th className="py-3 px-5 font-medium text-right">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06] text-xs">
                {overview.recent_sessions.map((session) => {
                  const outcomeBadge = getOutcomeBadge(session);
                  const statusBadge = getSessionStatusBadge(session.status);
                  return (
                    <tr
                      key={session.id}
                      className="hover:bg-white/[0.02] transition-colors"
                    >
                      <td className="py-3.5 px-5 font-mono text-[#F8FAFC] whitespace-nowrap">
                        {session.stripe_customer_id}
                      </td>
                      <td className="py-3.5 px-4 text-slate-200 whitespace-nowrap">
                        {session.subscription_tier}
                      </td>
                      <td className="py-3.5 px-4 whitespace-nowrap">
                        <span
                          className={`inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[11px] ${outcomeBadge.className}`}
                        >
                          {outcomeBadge.label}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 whitespace-nowrap">
                        <span
                          className={`inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[11px] ${statusBadge.className}`}
                        >
                          {statusBadge.label}
                        </span>
                      </td>
                      <td className="py-3.5 px-5 text-right font-mono text-[11px] text-[#8B95B0] whitespace-nowrap tabular-nums">
                        {formatUtcTimestamp(session.created_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
