"use client";

import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  CreditCard,
  ExternalLink,
  Link2,
  Link2Off,
  Receipt,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type {
  AttributionItem,
  BillingCheckoutResponse,
  BillingPortalResponse,
  BillingSyncResponse,
  CommissionLedgerItem,
  ConnectDisconnectResponse,
  ConnectStartResponse,
  PortalLedgerResponse,
  PortalTenantResponse,
} from "@/lib/portal-types";
import { usePortalWorkspace } from "./PortalWorkspaceContext";

type LedgerLimitOption = 25 | 50 | 100;
type LedgerTab = "entries" | "attributions";

interface CallbackBanner {
  key: string;
  tone: "success" | "warning" | "error";
  title: string;
  description: string;
}

interface StatusBadgeStyle {
  label: string;
  className: string;
}

const CONNECT_ERROR_MESSAGES: Record<string, string> = {
  access_denied:
    "Stripe Connect authorization was cancelled before linking your account.",
  oauth_error: "Stripe returned an OAuth error during account connection.",
  invalid_state:
    "Invalid or expired Stripe Connect state token. Please try connecting again.",
  tenant_not_found:
    "Workspace record could not be located while linking Stripe Connect.",
  exchange_failed:
    "Failed to exchange the Stripe authorization code. Please retry.",
  account_already_linked:
    "That Stripe account is already linked to another Churn-Rescue workspace.",
};

function resolveCallbackBanner(
  connectParam: string | null,
  reasonParam: string | null,
  checkoutParam: string | null
): CallbackBanner | null {
  const key = `${connectParam ?? ""}|${reasonParam ?? ""}|${checkoutParam ?? ""}`;
  if (connectParam === "success") {
    return {
      key,
      tone: "success",
      title: "Stripe Connect linked",
      description:
        "Your Stripe account is now connected for live retention pauses, discounts, downsells, and trial extensions.",
    };
  }
  if (connectParam === "error") {
    const desc =
      (reasonParam && CONNECT_ERROR_MESSAGES[reasonParam]) ||
      "Unable to complete Stripe Connect onboarding. Please retry.";
    return {
      key,
      tone: "error",
      title: "Stripe Connect failed",
      description: desc,
    };
  }
  if (checkoutParam === "success") {
    return {
      key,
      tone: "success",
      title: "Platform billing checkout completed",
      description:
        "Stripe Checkout finished. Webhook synchronization updates your billing status automatically.",
    };
  }
  if (checkoutParam === "cancelled") {
    return {
      key,
      tone: "warning",
      title: "Platform billing checkout cancelled",
      description:
        "No subscription was activated. You can start platform billing checkout whenever you are ready.",
    };
  }
  return null;
}

function extractFastApiError(payload: unknown): string {
  if (typeof payload === "object" && payload !== null) {
    const record = payload as Record<string, unknown>;
    if (typeof record.detail === "string" && record.detail.trim()) {
      return record.detail;
    }
    if (Array.isArray(record.detail) && record.detail.length > 0) {
      const first = record.detail[0];
      if (
        typeof first === "object" &&
        first !== null &&
        typeof (first as Record<string, unknown>).msg === "string"
      ) {
        return (first as Record<string, unknown>).msg as string;
      }
    }
  }
  return "Request failed. Please try again.";
}

function isSafeHttpsUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "https:" && Boolean(parsed.hostname);
  } catch {
    return false;
  }
}

function formatMoneyFromCents(cents: number, currency = "usd"): string {
  const normalizedCurrency = currency.trim().toUpperCase() || "USD";
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: normalizedCurrency,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(cents / 100);
  } catch {
    return `$${(cents / 100).toFixed(2)}`;
  }
}

function formatCommissionPercent(bps: number): string {
  return `${(bps / 100).toFixed(2).replace(/\.00$/, "")}%`;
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

function getConnectBadge(statusValue: string): StatusBadgeStyle {
  switch (statusValue) {
    case "CONNECTED":
      return {
        label: "CONNECTED",
        className:
          "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
      };
    case "DISCONNECTED":
      return {
        label: "DISCONNECTED",
        className: "border-amber-500/30 bg-amber-500/10 text-amber-300",
      };
    case "NOT_CONNECTED":
    default:
      return {
        label: statusValue || "NOT_CONNECTED",
        className: "border-white/15 bg-[#050814] text-slate-300",
      };
  }
}

function getBillingBadge(statusValue: string): StatusBadgeStyle {
  switch (statusValue) {
    case "ACTIVE":
      return {
        label: "ACTIVE",
        className:
          "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
      };
    case "PAST_DUE":
      return {
        label: "PAST_DUE",
        className: "border-amber-500/30 bg-amber-500/10 text-amber-300",
      };
    case "CANCELLED":
      return {
        label: "CANCELLED",
        className: "border-red-500/30 bg-red-500/10 text-red-300",
      };
    case "INACTIVE":
    default:
      return {
        label: statusValue || "INACTIVE",
        className: "border-white/15 bg-[#050814] text-slate-300",
      };
  }
}

function getAttributionStatusBadge(statusValue: string): StatusBadgeStyle {
  switch (statusValue) {
    case "ACTIVE":
      return {
        label: "ACTIVE",
        className:
          "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
      };
    case "COMPLETED":
      return {
        label: "COMPLETED",
        className: "border-[#3B66FF]/40 bg-[#1B348A]/35 text-[#9BB8FF]",
      };
    case "CHURNED":
      return {
        label: "CHURNED",
        className: "border-red-500/30 bg-red-500/10 text-red-300",
      };
    default:
      return {
        label: statusValue,
        className: "border-white/10 bg-[#050814] text-[#8B95B0]",
      };
  }
}

function formatOutcomeLabel(outcome: string): string {
  switch (outcome) {
    case "PAUSED":
      return "Paused";
    case "DISCOUNTED":
      return "Discounted";
    case "DOWNGRADED":
      return "Downgraded";
    case "TRIAL_EXTENDED":
      return "Trial Extended";
    default:
      return outcome;
  }
}

function BillingSkeleton(): React.JSX.Element {
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="h-56 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
        <div className="h-56 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
      </div>
      <div className="h-72 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
    </div>
  );
}

export function BillingConnectWorkspace(): React.JSX.Element {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { refreshWorkspace } = usePortalWorkspace();

  const [tenant, setTenant] = useState<PortalTenantResponse | null>(null);
  const [tenantLoading, setTenantLoading] = useState<boolean>(true);
  const [tenantError, setTenantError] = useState<string | null>(null);

  const [ledgerLimit, setLedgerLimit] = useState<LedgerLimitOption>(50);
  const [ledger, setLedger] = useState<PortalLedgerResponse | null>(null);
  const [ledgerLoading, setLedgerLoading] = useState<boolean>(true);
  const [ledgerRefreshing, setLedgerRefreshing] = useState<boolean>(false);
  const [ledgerError, setLedgerError] = useState<string | null>(null);
  const [activeLedgerTab, setActiveLedgerTab] =
    useState<LedgerTab>("entries");

  const [connectBusy, setConnectBusy] = useState<boolean>(false);
  const [connectActionError, setConnectActionError] = useState<string | null>(
    null
  );
  const [showDisconnectModal, setShowDisconnectModal] =
    useState<boolean>(false);
  const [disconnectBusy, setDisconnectBusy] = useState<boolean>(false);
  const [disconnectError, setDisconnectError] = useState<string | null>(null);

  const [billingBusy, setBillingBusy] = useState<boolean>(false);
  const [billingSyncBusy, setBillingSyncBusy] = useState<boolean>(false);
  const [billingActionError, setBillingActionError] = useState<string | null>(
    null
  );
  const [syncFeedbackMsg, setSyncFeedbackMsg] = useState<string | null>(null);

  const [dismissedBannerKey, setDismissedBannerKey] = useState<string | null>(
    null
  );
  const refreshedCallbackRef = useRef<string | null>(null);
  const syncedCheckoutKeyRef = useRef<string | null>(null);

  const connectParam = searchParams.get("connect");
  const reasonParam = searchParams.get("reason");
  const checkoutParam = searchParams.get("checkout");
  const sessionIdParam = searchParams.get("session_id");

  const activeBanner = useMemo(() => {
    const resolved = resolveCallbackBanner(
      connectParam,
      reasonParam,
      checkoutParam
    );
    if (!resolved || resolved.key === dismissedBannerKey) {
      return null;
    }
    return resolved;
  }, [checkoutParam, connectParam, dismissedBannerKey, reasonParam]);

  useEffect(() => {
    const key = `${connectParam ?? ""}|${reasonParam ?? ""}|${checkoutParam ?? ""}`;
    if (
      (connectParam === "success" || checkoutParam === "success") &&
      refreshedCallbackRef.current !== key
    ) {
      refreshedCallbackRef.current = key;
      void refreshWorkspace();
    }
  }, [checkoutParam, connectParam, reasonParam, refreshWorkspace]);

  const fetchTenant = useCallback(async (): Promise<{
    data: PortalTenantResponse | null;
    error: string | null;
  }> => {
    try {
      const res = await fetch("/api/portal/tenant", {
        method: "GET",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        return { data: null, error: extractFastApiError(payload) };
      }
      return { data: payload as PortalTenantResponse, error: null };
    } catch {
      return {
        data: null,
        error: "Network error while loading workspace billing status.",
      };
    }
  }, []);

  const fetchLedger = useCallback(
    async (
      limit: LedgerLimitOption
    ): Promise<{
      data: PortalLedgerResponse | null;
      error: string | null;
    }> => {
      try {
        const res = await fetch(`/api/portal/ledger?limit=${limit}`, {
          method: "GET",
          cache: "no-store",
        });
        const payload: unknown = await res.json().catch(() => null);
        if (!res.ok) {
          return { data: null, error: extractFastApiError(payload) };
        }
        return { data: payload as PortalLedgerResponse, error: null };
      } catch {
        return {
          data: null,
          error: "Network error while loading commission ledger.",
        };
      }
    },
    []
  );

  useEffect(() => {
    let active = true;
    void Promise.all([fetchTenant(), fetchLedger(50)]).then(
      ([tenantResult, ledgerResult]) => {
        if (!active) {
          return;
        }
        setTenant(tenantResult.data);
        setTenantError(tenantResult.error);
        setTenantLoading(false);

        setLedger(ledgerResult.data);
        setLedgerError(ledgerResult.error);
        setLedgerLoading(false);
      }
    );
    return () => {
      active = false;
    };
  }, [fetchLedger, fetchTenant]);

  const handleRetryTenant = useCallback(() => {
    setTenantLoading(true);
    setTenantError(null);
    void fetchTenant().then(({ data, error }) => {
      setTenant(data);
      setTenantError(error);
      setTenantLoading(false);
    });
  }, [fetchTenant]);

  const runBillingSync = useCallback(
    async (sessionId: string | null, opts?: { isAutoSync?: boolean }) => {
      setBillingSyncBusy(true);
      setBillingActionError(null);
      setSyncFeedbackMsg(null);
      try {
        const trimmedSessionId = sessionId?.trim() ?? "";
        const res = await fetch("/api/portal/billing/sync", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            trimmedSessionId ? { session_id: trimmedSessionId } : {}
          ),
          cache: "no-store",
        });
        const payload: unknown = await res.json().catch(() => null);
        if (!res.ok) {
          setBillingActionError(extractFastApiError(payload));
          return;
        }

        const data = payload as BillingSyncResponse;
        setTenant((prev) =>
          prev
            ? {
                ...prev,
                billing_status: data.billing_status,
              }
            : prev
        );

        const { data: refreshedTenant } = await fetchTenant();
        if (refreshedTenant) {
          setTenant(refreshedTenant);
        }
        await refreshWorkspace();

        if (data.synced || !opts?.isAutoSync) {
          setSyncFeedbackMsg(data.detail);
        }
      } catch {
        setBillingActionError(
          "Network error while synchronizing Stripe billing status."
        );
      } finally {
        setBillingSyncBusy(false);
      }
    },
    [fetchTenant, refreshWorkspace]
  );

  useEffect(() => {
    if (checkoutParam !== "success") {
      return;
    }
    const syncKey = `success|${sessionIdParam ?? ""}`;
    if (syncedCheckoutKeyRef.current === syncKey) {
      return;
    }
    syncedCheckoutKeyRef.current = syncKey;
    void runBillingSync(sessionIdParam, { isAutoSync: true });
  }, [checkoutParam, runBillingSync, sessionIdParam]);

  const loadLedgerWithLimit = useCallback(
    (nextLimit: LedgerLimitOption) => {
      setLedgerLimit(nextLimit);
      if (ledger) {
        setLedgerRefreshing(true);
      } else {
        setLedgerLoading(true);
      }
      setLedgerError(null);
      void fetchLedger(nextLimit).then(({ data, error }) => {
        if (data) {
          setLedger(data);
        }
        setLedgerError(error);
        setLedgerLoading(false);
        setLedgerRefreshing(false);
      });
    },
    [fetchLedger, ledger]
  );

  const handleDismissBanner = useCallback(() => {
    if (activeBanner) {
      setDismissedBannerKey(activeBanner.key);
    }
    router.replace("/dashboard/billing", { scroll: false });
  }, [activeBanner, router]);

  const handleStartConnect = useCallback(async () => {
    setConnectBusy(true);
    setConnectActionError(null);
    try {
      const res = await fetch("/api/portal/connect/start", {
        method: "GET",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        setConnectActionError(extractFastApiError(payload));
        setConnectBusy(false);
        return;
      }

      const data = payload as ConnectStartResponse;
      if (!data.authorize_url || !isSafeHttpsUrl(data.authorize_url)) {
        setConnectActionError(
          "Received an invalid Stripe Connect redirect URL."
        );
        setConnectBusy(false);
        return;
      }

      window.location.assign(data.authorize_url);
    } catch {
      setConnectActionError("Network error while starting Stripe Connect.");
      setConnectBusy(false);
    }
  }, []);

  const handleConfirmDisconnect = useCallback(async () => {
    setDisconnectBusy(true);
    setDisconnectError(null);
    try {
      const res = await fetch("/api/portal/connect/disconnect", {
        method: "POST",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        setDisconnectError(extractFastApiError(payload));
        setDisconnectBusy(false);
        return;
      }

      const data = payload as ConnectDisconnectResponse;
      setTenant((prev) =>
        prev
          ? {
              ...prev,
              stripe_connect_status: data.stripe_connect_status,
              stripe_account_id: data.stripe_account_id,
            }
          : prev
      );
      setShowDisconnectModal(false);
      await refreshWorkspace();
    } catch {
      setDisconnectError("Network error while disconnecting Stripe account.");
    } finally {
      setDisconnectBusy(false);
    }
  }, [refreshWorkspace]);

  const handleBillingCheckout = useCallback(async () => {
    setBillingBusy(true);
    setBillingActionError(null);
    try {
      const res = await fetch("/api/portal/billing/checkout", {
        method: "POST",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        setBillingActionError(extractFastApiError(payload));
        setBillingBusy(false);
        return;
      }

      const data = payload as BillingCheckoutResponse;
      if (!data.checkout_url || !isSafeHttpsUrl(data.checkout_url)) {
        setBillingActionError(
          "Received an invalid Stripe Checkout redirect URL."
        );
        setBillingBusy(false);
        return;
      }

      window.location.assign(data.checkout_url);
    } catch {
      setBillingActionError(
        "Network error while launching Stripe Checkout."
      );
      setBillingBusy(false);
    }
  }, []);

  const handleBillingPortal = useCallback(async () => {
    setBillingBusy(true);
    setBillingActionError(null);
    try {
      const res = await fetch("/api/portal/billing/portal", {
        method: "POST",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        setBillingActionError(extractFastApiError(payload));
        setBillingBusy(false);
        return;
      }

      const data = payload as BillingPortalResponse;
      if (!data.portal_url || !isSafeHttpsUrl(data.portal_url)) {
        setBillingActionError(
          "Received an invalid Stripe Billing Portal URL."
        );
        setBillingBusy(false);
        return;
      }

      window.location.assign(data.portal_url);
    } catch {
      setBillingActionError(
        "Network error while opening Stripe Billing Portal."
      );
      setBillingBusy(false);
    }
  }, []);

  const attributionById = useMemo(() => {
    const map = new Map<string, AttributionItem>();
    if (ledger) {
      for (const attr of ledger.attributions) {
        map.set(attr.id, attr);
      }
    }
    return map;
  }, [ledger]);

  if (tenantLoading && ledgerLoading) {
    return <BillingSkeleton />;
  }

  const isConnected = tenant?.stripe_connect_status === "CONNECTED";
  const connectBadge = getConnectBadge(
    tenant?.stripe_connect_status ?? "NOT_CONNECTED"
  );
  const billingStatus = tenant?.billing_status ?? "INACTIVE";
  const billingBadge = getBillingBadge(billingStatus);
  const hasManageableBilling =
    billingStatus === "ACTIVE" ||
    billingStatus === "PAST_DUE" ||
    billingStatus === "CANCELLED";
  const needsCheckoutActivation =
    billingStatus === "INACTIVE" || billingStatus === "CANCELLED";

  return (
    <div className="space-y-6">
      {/* Redirect Callback Banner */}
      {activeBanner && (
        <div
          className={`rounded-xl border px-4 py-3.5 flex items-start justify-between gap-4 ${
            activeBanner.tone === "success"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : activeBanner.tone === "warning"
                ? "border-amber-500/30 bg-amber-500/10 text-amber-200"
                : "border-red-900/60 bg-red-950/30 text-red-200"
          }`}
        >
          <div className="flex items-start gap-2.5 text-xs">
            {activeBanner.tone === "success" ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5" />
            ) : activeBanner.tone === "warning" ? (
              <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
            ) : (
              <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
            )}
            <div className="space-y-0.5">
              <div className="font-semibold">{activeBanner.title}</div>
              <p className="opacity-90 leading-relaxed">
                {checkoutParam === "success" && billingSyncBusy
                  ? "Syncing billing status..."
                  : activeBanner.description}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleDismissBanner}
            aria-label="Dismiss notification"
            className="rounded-md p-1 opacity-70 hover:opacity-100 hover:bg-white/5 transition-colors cursor-pointer shrink-0"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {tenantError && !tenant ? (
        <div className="rounded-2xl border border-red-900/50 bg-red-950/20 p-6 space-y-4">
          <div className="flex items-center gap-2 text-xs font-medium text-red-300">
            <AlertCircle className="h-4 w-4 text-red-400 shrink-0" />
            <span>Unable to load workspace Connect &amp; Billing status</span>
          </div>
          <p className="text-xs text-[#8B95B0]">{tenantError}</p>
          <button
            type="button"
            onClick={handleRetryTenant}
            className="inline-flex items-center gap-1.5 h-9 rounded-md bg-white px-3.5 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Retry</span>
          </button>
        </div>
      ) : (
        /* Section A & B: Stripe Connect + Platform Billing */
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Section A: Stripe Connect Card */}
          <section className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] p-5 sm:p-6 flex flex-col justify-between gap-5">
            <div className="space-y-4">
              <div className="flex items-start justify-between gap-3">
                <div className="space-y-1">
                  <div className="inline-flex items-center gap-2 text-sm font-semibold text-[#F8FAFC]">
                    <Link2 className="h-4 w-4 text-[#7EA6FF]" />
                    <h2>Stripe Connect (Customer Billing)</h2>
                  </div>
                  <p className="text-xs text-[#8B95B0] leading-relaxed">
                    Authorizes Churn-Rescue to inspect active subscriber plans
                    and execute retention pauses, discounts, downsells, and
                    trial extensions directly inside your Stripe account.
                  </p>
                </div>
                <span
                  className={`inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[10px] shrink-0 ${connectBadge.className}`}
                >
                  {connectBadge.label}
                </span>
              </div>

              <div className="rounded-xl border border-white/[0.08] bg-[#050814] p-3.5 space-y-2 text-xs">
                <div className="flex items-center justify-between gap-3">
                  <span className="text-[#8B95B0]">Connected Account ID</span>
                  <span className="font-mono text-[#F8FAFC]">
                    {tenant?.stripe_account_id ?? "Not linked"}
                  </span>
                </div>
                {tenant && (
                  <div className="flex items-center justify-between gap-3">
                    <span className="text-[#8B95B0]">Last Updated</span>
                    <span className="font-mono text-[11px] text-[#8B95B0] tabular-nums">
                      {formatUtcTimestamp(tenant.updated_at)}
                    </span>
                  </div>
                )}
              </div>

              {connectActionError && (
                <div className="rounded-lg border border-red-900/60 bg-red-950/30 px-3.5 py-2.5 flex items-start gap-2 text-xs text-red-200">
                  <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
                  <span>{connectActionError}</span>
                </div>
              )}
            </div>

            <div className="pt-3 border-t border-white/[0.07] flex flex-wrap items-center justify-between gap-3">
              {isConnected ? (
                <>
                  <span className="text-[11px] text-emerald-300/90">
                    Ready to execute retention offers via Connect OAuth.
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setDisconnectError(null);
                      setShowDisconnectModal(true);
                    }}
                    className="inline-flex items-center gap-1.5 h-9 rounded-md border border-red-900/60 bg-red-950/30 px-3.5 text-xs font-medium text-red-200 hover:bg-red-950/60 transition-colors cursor-pointer"
                  >
                    <Link2Off className="h-3.5 w-3.5" />
                    <span>Disconnect Stripe</span>
                  </button>
                </>
              ) : (
                <>
                  <span className="text-[11px] text-[#8B95B0]">
                    Standard OAuth link takes ~30 seconds.
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleStartConnect()}
                    disabled={connectBusy}
                    className="inline-flex items-center gap-2 h-9 rounded-md bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 disabled:opacity-50 transition-colors cursor-pointer"
                  >
                    {connectBusy ? (
                      <>
                        <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                        <span>Redirecting...</span>
                      </>
                    ) : (
                      <>
                        <span>Connect Stripe Account</span>
                        <ExternalLink className="h-3.5 w-3.5" />
                      </>
                    )}
                  </button>
                </>
              )}
            </div>
          </section>

          {/* Section B: Hybrid RaaS Platform Billing Card */}
          <section className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] p-5 sm:p-6 flex flex-col justify-between gap-5">
            <div className="space-y-4">
              <div className="flex items-start justify-between gap-3">
                <div className="space-y-1">
                  <div className="inline-flex items-center gap-2 text-sm font-semibold text-[#F8FAFC]">
                    <CreditCard className="h-4 w-4 text-[#7EA6FF]" />
                    <h2>Hybrid RaaS Platform Billing</h2>
                  </div>
                  <p className="text-xs text-[#8B95B0] leading-relaxed">
                    Base monthly platform subscription plus a 10% performance
                    commission metered strictly on verified saved subscriber
                    renewals (up to 3 billing cycles per save).
                  </p>
                </div>
                <span
                  className={`inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[10px] shrink-0 ${billingBadge.className}`}
                >
                  {billingBadge.label}
                </span>
              </div>

              <div className="rounded-xl border border-white/[0.08] bg-[#050814] p-3.5 space-y-2 text-xs">
                <div className="flex items-center justify-between gap-3">
                  <span className="text-[#8B95B0]">Performance Fee Rate</span>
                  <span className="font-mono text-[#F8FAFC] tabular-nums">
                    10.00% · Max 3 cycles / save
                  </span>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <span className="text-[#8B95B0]">Workspace Status</span>
                  <span className="font-mono text-slate-300">
                    {tenant?.company_name ?? "Workspace"} ({billingStatus})
                  </span>
                </div>
              </div>

              {billingActionError && (
                <div className="rounded-lg border border-red-900/60 bg-red-950/30 px-3.5 py-2.5 flex items-start gap-2 text-xs text-red-200">
                  <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
                  <span>{billingActionError}</span>
                </div>
              )}

              {billingSyncBusy && (
                <div className="rounded-lg border border-[#3B66FF]/40 bg-[#1B348A]/25 px-3.5 py-2.5 flex items-center gap-2 text-xs text-[#9BB8FF]">
                  <RefreshCw className="h-3.5 w-3.5 animate-spin shrink-0" />
                  <span>Syncing billing status...</span>
                </div>
              )}

              {!billingSyncBusy && syncFeedbackMsg && !billingActionError && (
                <div className="rounded-lg border border-white/[0.09] bg-[#050814] px-3.5 py-2.5 flex items-center gap-2 text-xs text-slate-200">
                  <CheckCircle2 className="h-3.5 w-3.5 text-[#7EA6FF] shrink-0" />
                  <span>{syncFeedbackMsg}</span>
                </div>
              )}
            </div>

            <div className="pt-3 border-t border-white/[0.07] flex flex-wrap items-center justify-between gap-3">
              <span className="text-[11px] text-[#8B95B0]">
                Zero charge for declined or failed rescues.
              </span>
              <div className="flex flex-wrap items-center gap-2.5">
                {hasManageableBilling && (
                  <button
                    type="button"
                    onClick={() => void handleBillingPortal()}
                    disabled={billingBusy || billingSyncBusy}
                    className={`inline-flex items-center gap-1.5 h-9 rounded-md px-4 text-xs font-medium disabled:opacity-50 transition-colors cursor-pointer ${
                      needsCheckoutActivation
                        ? "border border-white/10 bg-white/[0.04] text-slate-100 hover:bg-white/[0.08]"
                        : "bg-white text-[#03040A] hover:bg-slate-100"
                    }`}
                  >
                    {billingBusy ? (
                      <>
                        <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                        <span>Opening...</span>
                      </>
                    ) : (
                      <>
                        <span>Manage Billing &amp; Invoices</span>
                        <ExternalLink className="h-3.5 w-3.5" />
                      </>
                    )}
                  </button>
                )}

                {needsCheckoutActivation && (
                  <>
                    <button
                      type="button"
                      onClick={() =>
                        void runBillingSync(null, { isAutoSync: false })
                      }
                      disabled={billingBusy || billingSyncBusy}
                      className="inline-flex items-center gap-1.5 h-9 rounded-md border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-200 hover:border-[#3B66FF]/50 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
                    >
                      <RefreshCw
                        className={`h-3.5 w-3.5 ${
                          billingSyncBusy ? "animate-spin text-[#7EA6FF]" : ""
                        }`}
                      />
                      <span>
                        {billingSyncBusy ? "Syncing..." : "Sync Status"}
                      </span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleBillingCheckout()}
                      disabled={billingBusy || billingSyncBusy}
                      className="inline-flex items-center gap-1.5 h-9 rounded-md bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 disabled:opacity-50 transition-colors cursor-pointer"
                    >
                      {billingBusy ? (
                        <>
                          <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                          <span>Redirecting...</span>
                        </>
                      ) : (
                        <>
                          <span>Activate Platform Billing</span>
                          <ExternalLink className="h-3.5 w-3.5" />
                        </>
                      )}
                    </button>
                  </>
                )}
              </div>
            </div>
          </section>
        </div>
      )}

      {/* Section C: Commission Ledger */}
      <section className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] overflow-hidden">
        <div className="px-5 py-4 border-b border-white/[0.07] flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-0.5">
            <div className="inline-flex items-center gap-2 text-sm font-semibold text-[#F8FAFC]">
              <Receipt className="h-4 w-4 text-[#7EA6FF]" />
              <h2>Commission Ledger &amp; Attributions</h2>
            </div>
            <p className="text-xs text-[#8B95B0]">
              Verified renewal invoices and 3-cycle attribution tracking for{" "}
              {tenant?.company_name ?? "your workspace"}.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-md border border-white/[0.08] bg-[#050814] p-0.5">
              <button
                type="button"
                onClick={() => setActiveLedgerTab("entries")}
                className={`rounded px-2.5 py-1 font-mono text-[11px] transition-colors cursor-pointer ${
                  activeLedgerTab === "entries"
                    ? "bg-[#2548FF] text-white"
                    : "text-[#8B95B0] hover:text-slate-200"
                }`}
              >
                Invoice Entries ({ledger?.entries.length ?? 0})
              </button>
              <button
                type="button"
                onClick={() => setActiveLedgerTab("attributions")}
                className={`rounded px-2.5 py-1 font-mono text-[11px] transition-colors cursor-pointer ${
                  activeLedgerTab === "attributions"
                    ? "bg-[#2548FF] text-white"
                    : "text-[#8B95B0] hover:text-slate-200"
                }`}
              >
                Attributions ({ledger?.attributions.length ?? 0})
              </button>
            </div>

            <label className="inline-flex items-center gap-1.5 text-[11px] text-[#8B95B0]">
              <span>Limit</span>
              <select
                aria-label="Ledger row limit"
                value={ledgerLimit}
                onChange={(e) => {
                  const val = Number(e.target.value);
                  if (val === 25 || val === 50 || val === 100) {
                    loadLedgerWithLimit(val);
                  }
                }}
                className="h-8 rounded-md border border-white/[0.10] bg-[#050814] px-2 font-mono text-[11px] text-slate-200 focus:outline-none focus:border-[#3B66FF] cursor-pointer"
              >
                <option value={25}>25</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </label>

            <button
              type="button"
              onClick={() => loadLedgerWithLimit(ledgerLimit)}
              disabled={ledgerRefreshing || ledgerLoading}
              className="inline-flex items-center gap-1.5 h-8 rounded-md border border-white/10 bg-white/[0.04] px-2.5 text-[11px] font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
            >
              <RefreshCw
                className={`h-3 w-3 ${
                  ledgerRefreshing || ledgerLoading ? "animate-spin" : ""
                }`}
              />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {/* Summary Strip */}
        {ledger && (
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-px bg-white/[0.07] border-b border-white/[0.07]">
            <div className="bg-[#050814]/90 p-4 space-y-1">
              <div className="text-[11px] text-[#8B95B0]">
                Verified Saved Revenue
              </div>
              <div className="text-base font-semibold text-[#F8FAFC] tabular-nums">
                {formatMoneyFromCents(ledger.summary.total_invoice_paid_cents)}
              </div>
            </div>
            <div className="bg-[#050814]/90 p-4 space-y-1">
              <div className="text-[11px] text-[#8B95B0]">
                Total 10% Commission
              </div>
              <div className="text-base font-semibold text-[#F8FAFC] tabular-nums">
                {formatMoneyFromCents(
                  ledger.summary.total_commission_due_cents
                )}
              </div>
            </div>
            <div className="bg-[#050814]/90 p-4 space-y-1">
              <div className="text-[11px] text-[#8B95B0]">
                Active Attributions
              </div>
              <div className="text-base font-semibold text-[#F8FAFC] tabular-nums">
                {ledger.summary.active_attributions_count}
              </div>
            </div>
            <div className="bg-[#050814]/90 p-4 space-y-1">
              <div className="text-[11px] text-[#8B95B0]">
                Completed / Churned
              </div>
              <div className="text-base font-semibold text-[#F8FAFC] tabular-nums">
                {ledger.summary.completed_attributions_count} /{" "}
                {ledger.summary.churned_attributions_count}
              </div>
            </div>
          </div>
        )}

        {ledgerError ? (
          <div className="p-6 space-y-3">
            <div className="flex items-center gap-2 text-xs font-medium text-red-300">
              <AlertCircle className="h-4 w-4 text-red-400 shrink-0" />
              <span>Failed to load commission ledger</span>
            </div>
            <p className="text-xs text-[#8B95B0]">{ledgerError}</p>
            <button
              type="button"
              onClick={() => loadLedgerWithLimit(ledgerLimit)}
              className="inline-flex items-center gap-1.5 h-8 rounded-md bg-white px-3 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Retry</span>
            </button>
          </div>
        ) : ledgerLoading || !ledger ? (
          <div className="p-6 space-y-3">
            <div className="h-10 rounded bg-[#050814]/80 animate-pulse" />
            <div className="h-10 rounded bg-[#050814]/80 animate-pulse" />
          </div>
        ) : activeLedgerTab === "entries" ? (
          ledger.entries.length === 0 ? (
            <div className="p-8 sm:p-10 text-center space-y-3">
              <div className="mx-auto h-10 w-10 rounded-xl border border-white/[0.08] bg-[#050814] flex items-center justify-center text-[#7EA6FF]">
                <Receipt className="h-5 w-5" />
              </div>
              <h3 className="text-sm font-medium text-[#F8FAFC]">
                No commission entries recorded yet
              </h3>
              <p className="text-xs text-[#8B95B0] max-w-md mx-auto leading-relaxed">
                Commissions appear automatically once Churn-Rescue verifies
                paid subscriber renewal invoices via Stripe Connect webhooks
                (up to 3 paid cycles per save).
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-white/[0.07] bg-[#050814]/75 font-mono text-[11px] uppercase tracking-wider text-[#8B95B0]">
                    <th className="py-3 px-5 font-medium">Recorded</th>
                    <th className="py-3 px-4 font-medium">Customer / Sub</th>
                    <th className="py-3 px-4 font-medium">Save Outcome</th>
                    <th className="py-3 px-4 font-medium">Cycle</th>
                    <th className="py-3 px-4 font-medium text-right">
                      Paid Invoice
                    </th>
                    <th className="py-3 px-4 font-medium text-right">
                      Commission
                    </th>
                    <th className="py-3 px-5 font-medium">Stripe Invoice</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.06] text-xs">
                  {ledger.entries.map((entry: CommissionLedgerItem) => {
                    const attr = attributionById.get(entry.attribution_id);
                    const attrStatusBadge = attr
                      ? getAttributionStatusBadge(attr.status)
                      : null;
                    return (
                      <tr
                        key={entry.id}
                        className="hover:bg-[#0D1530]/65 transition-colors"
                      >
                        <td className="py-3.5 px-5 font-mono text-[11px] text-[#8B95B0] whitespace-nowrap tabular-nums">
                          {formatUtcTimestamp(entry.created_at)}
                        </td>
                        <td className="py-3.5 px-4 whitespace-nowrap">
                          <div className="font-mono text-slate-200">
                            {attr?.stripe_customer_id ?? entry.stripe_subscription_id}
                          </div>
                          <div className="font-mono text-[10px] text-[#8B95B0]">
                            {entry.stripe_subscription_id}
                          </div>
                        </td>
                        <td className="py-3.5 px-4 whitespace-nowrap">
                          <div className="flex items-center gap-2">
                            <span className="text-slate-200">
                              {attr
                                ? formatOutcomeLabel(attr.saved_outcome)
                                : "Saved"}
                            </span>
                            {attrStatusBadge && (
                              <span
                                className={`inline-flex items-center rounded-md border px-1.5 py-0.5 font-mono text-[10px] ${attrStatusBadge.className}`}
                              >
                                {attrStatusBadge.label}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-3.5 px-4 font-mono text-slate-300 whitespace-nowrap tabular-nums">
                          Cycle {entry.cycle_number}
                          {attr ? `/${attr.cycles_total}` : "/3"}
                        </td>
                        <td className="py-3.5 px-4 text-right font-mono text-slate-200 whitespace-nowrap tabular-nums">
                          {formatMoneyFromCents(
                            entry.invoice_paid_cents,
                            entry.currency
                          )}
                        </td>
                        <td className="py-3.5 px-4 text-right whitespace-nowrap tabular-nums">
                          <div className="font-mono font-medium text-emerald-300">
                            {formatMoneyFromCents(
                              entry.commission_due_cents,
                              entry.currency
                            )}
                          </div>
                          <div className="font-mono text-[10px] text-[#8B95B0]">
                            {formatCommissionPercent(entry.commission_rate_bps)}
                          </div>
                        </td>
                        <td className="py-3.5 px-5 font-mono text-[11px] text-[#8B95B0] whitespace-nowrap">
                          {entry.stripe_invoice_id}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )
        ) : ledger.attributions.length === 0 ? (
          <div className="p-8 sm:p-10 text-center space-y-3">
            <div className="mx-auto h-10 w-10 rounded-xl border border-white/[0.08] bg-[#050814] flex items-center justify-center text-[#7EA6FF]">
              <Receipt className="h-5 w-5" />
            </div>
            <h3 className="text-sm font-medium text-[#F8FAFC]">
              No saved attributions yet
            </h3>
            <p className="text-xs text-[#8B95B0] max-w-md mx-auto leading-relaxed">
              An attribution record is created automatically whenever a
              subscriber accepts a pause, discount, downsell, or trial
              extension offer.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-white/[0.07] bg-[#050814]/75 font-mono text-[11px] uppercase tracking-wider text-[#8B95B0]">
                  <th className="py-3 px-5 font-medium">Created</th>
                  <th className="py-3 px-4 font-medium">Customer</th>
                  <th className="py-3 px-4 font-medium">Subscription</th>
                  <th className="py-3 px-4 font-medium">Save Outcome</th>
                  <th className="py-3 px-4 font-medium">Cycles Billed</th>
                  <th className="py-3 px-4 font-medium">Rate</th>
                  <th className="py-3 px-5 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06] text-xs">
                {ledger.attributions.map((attr: AttributionItem) => {
                  const statusBadge = getAttributionStatusBadge(attr.status);
                  return (
                    <tr
                      key={attr.id}
                      className="hover:bg-[#0D1530]/65 transition-colors"
                    >
                      <td className="py-3.5 px-5 font-mono text-[11px] text-[#8B95B0] whitespace-nowrap tabular-nums">
                        {formatUtcTimestamp(attr.created_at)}
                      </td>
                      <td className="py-3.5 px-4 font-mono text-slate-200 whitespace-nowrap">
                        {attr.stripe_customer_id}
                      </td>
                      <td className="py-3.5 px-4 font-mono text-[11px] text-[#8B95B0] whitespace-nowrap">
                        {attr.stripe_subscription_id}
                      </td>
                      <td className="py-3.5 px-4 text-slate-200 whitespace-nowrap">
                        {formatOutcomeLabel(attr.saved_outcome)}
                      </td>
                      <td className="py-3.5 px-4 font-mono text-slate-300 whitespace-nowrap tabular-nums">
                        {attr.cycles_billed}/{attr.cycles_total}
                      </td>
                      <td className="py-3.5 px-4 font-mono text-slate-300 whitespace-nowrap tabular-nums">
                        {formatCommissionPercent(attr.commission_rate_bps)}
                      </td>
                      <td className="py-3.5 px-5 whitespace-nowrap">
                        <span
                          className={`inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[11px] ${statusBadge.className}`}
                        >
                          {statusBadge.label}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Disconnect Stripe Connect Confirmation Modal */}
      {showDisconnectModal && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-xs"
        >
          <div className="max-w-md w-full rounded-2xl border border-white/[0.10] bg-[#080C1B] p-6 space-y-5 shadow-[0_24px_80px_-24px_rgba(3,4,10,0.95),0_0_60px_-20px_rgba(37,72,255,0.28)]">
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-1.5">
                <div className="inline-flex items-center gap-2 rounded-md border border-red-900/60 bg-red-950/30 px-2.5 py-1 font-mono text-[11px] text-red-300">
                  <ShieldAlert className="h-3.5 w-3.5" />
                  <span>Confirm Disconnect</span>
                </div>
                <h3 className="text-base font-semibold text-[#F8FAFC]">
                  Disconnect Stripe Account?
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setShowDisconnectModal(false)}
                disabled={disconnectBusy}
                aria-label="Cancel disconnect"
                className="rounded-md p-1 text-[#8B95B0] hover:bg-white/[0.08] hover:text-[#F8FAFC] transition-colors cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <p className="text-xs text-[#8B95B0] leading-relaxed">
              Live retention offers (pauses, discounts, downsells, and trial
              extensions) cannot execute in Stripe while{" "}
              <span className="font-mono text-slate-200">
                {tenant?.stripe_account_id ?? "your account"}
              </span>{" "}
              is disconnected.
            </p>

            {disconnectError && (
              <div className="rounded-lg border border-red-900/60 bg-red-950/30 px-3.5 py-2.5 flex items-start gap-2 text-xs text-red-200">
                <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
                <span>{disconnectError}</span>
              </div>
            )}

            <div className="flex items-center justify-end gap-2.5 pt-2">
              <button
                type="button"
                onClick={() => setShowDisconnectModal(false)}
                disabled={disconnectBusy}
                className="h-9 rounded-md border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmDisconnect()}
                disabled={disconnectBusy}
                className="inline-flex items-center gap-1.5 h-9 rounded-md bg-red-600 px-4 text-xs font-medium text-white hover:bg-red-500 disabled:opacity-50 transition-colors cursor-pointer"
              >
                {disconnectBusy ? (
                  <>
                    <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                    <span>Disconnecting...</span>
                  </>
                ) : (
                  <span>Disconnect Stripe</span>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
