"use client";

import {
  AlertCircle,
  ArrowDownCircle,
  Check,
  CheckCircle2,
  Clock,
  ExternalLink,
  Layers,
  PauseCircle,
  Percent,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  formStateFromTenant,
  getEffectiveActiveIntents,
  type OfferPolicyFormState,
  RETENTION_INTENT_OPTIONS,
  serializeOfferPolicyForm,
  validateAndBuildPolicyPayload,
} from "@/lib/policy-schema";
import type {
  PortalTenantResponse,
  RetentionOfferIntent,
} from "@/lib/portal-types";
import { usePortalWorkspace } from "./PortalWorkspaceContext";

interface IntentMetadata {
  label: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
}

const INTENT_METADATA: Record<RetentionOfferIntent, IntentMetadata> = {
  OFFER_PAUSE: {
    label: "Subscription Pause",
    description:
      "Temporarily pauses Stripe collection for inactive or seasonal accounts.",
    icon: PauseCircle,
  },
  OFFER_DISCOUNT: {
    label: "Retention Discount",
    description:
      "Applies a capped coupon to active price-sensitive subscribers.",
    icon: Percent,
  },
  OFFER_DOWNSELL: {
    label: "Lite Plan Downgrade",
    description:
      "Proration-free switch to a lower-tier Stripe Price (requires Lite Price ID).",
    icon: ArrowDownCircle,
  },
  OFFER_TRIAL_EXTENSION: {
    label: "Trial Extension",
    description:
      "Extends trial_end for trialing accounts needing setup assistance.",
    icon: Clock,
  },
};

const DISCOUNT_PRESETS: readonly number[] = [0, 10, 20, 30, 50];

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
  return "Unable to save offer policy. Please check your inputs and retry.";
}

function clampInt(rawValue: string, min: number, max: number): number {
  if (!rawValue.trim()) {
    return min;
  }
  const parsed = Number.parseInt(rawValue, 10);
  if (Number.isNaN(parsed)) {
    return min;
  }
  return Math.max(min, Math.min(max, parsed));
}

function EditorSkeleton(): React.JSX.Element {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
      <div className="lg:col-span-8 space-y-6">
        {[0, 1, 2].map((idx) => (
          <div
            key={idx}
            className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-6 space-y-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]"
          >
            <div className="h-4 w-44 rounded bg-white/[0.08] animate-pulse" />
            <div className="h-3 w-72 rounded bg-white/[0.05] animate-pulse" />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2">
              <div className="h-20 rounded-xl bg-[#050814]/80 animate-pulse" />
              <div className="h-20 rounded-xl bg-[#050814]/80 animate-pulse" />
            </div>
          </div>
        ))}
      </div>
      <div className="lg:col-span-4">
        <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-6 space-y-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
          <div className="h-4 w-40 rounded bg-white/[0.08] animate-pulse" />
          <div className="h-28 rounded-xl bg-[#050814]/80 animate-pulse" />
          <div className="h-20 rounded-xl bg-[#050814]/80 animate-pulse" />
        </div>
      </div>
    </div>
  );
}

interface FieldErrorProps {
  message: string | undefined;
}

function FieldErrorText({
  message,
}: FieldErrorProps): React.JSX.Element | null {
  if (!message) {
    return null;
  }
  return <p className="text-[11px] text-red-400 mt-1">{message}</p>;
}

export function OfferPolicyEditor(): React.JSX.Element {
  const { refreshWorkspace } = usePortalWorkspace();
  const [savedForm, setSavedForm] = useState<OfferPolicyFormState | null>(null);
  const [form, setForm] = useState<OfferPolicyFormState | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(
    null
  );
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const fetchTenantConfig = useCallback(async (): Promise<{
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
        error: "Network error while loading offer policy settings.",
      };
    }
  }, []);

  useEffect(() => {
    let active = true;
    void fetchTenantConfig().then(({ data, error }) => {
      if (!active) {
        return;
      }
      if (data) {
        const normalized = formStateFromTenant(data);
        setSavedForm(normalized);
        setForm(normalized);
        setLoadError(null);
      } else {
        setLoadError(error ?? "Unable to load tenant policy.");
      }
      setIsLoading(false);
    });
    return () => {
      active = false;
    };
  }, [fetchTenantConfig]);

  const handleRetryLoad = useCallback(() => {
    setIsLoading(true);
    setLoadError(null);
    void fetchTenantConfig().then(({ data, error }) => {
      if (data) {
        const normalized = formStateFromTenant(data);
        setSavedForm(normalized);
        setForm(normalized);
        setLoadError(null);
      } else {
        setLoadError(error ?? "Unable to load tenant policy.");
      }
      setIsLoading(false);
    });
  }, [fetchTenantConfig]);

  const isDirty = useMemo(() => {
    if (!form || !savedForm) {
      return false;
    }
    return serializeOfferPolicyForm(form) !== serializeOfferPolicyForm(savedForm);
  }, [form, savedForm]);

  const liveValidation = useMemo(() => {
    if (!form) {
      return null;
    }
    return validateAndBuildPolicyPayload(form);
  }, [form]);

  const effectiveIntents = useMemo(() => {
    if (!form) {
      return [];
    }
    return getEffectiveActiveIntents(form);
  }, [form]);

  const updateForm = useCallback(
    (updater: (prev: OfferPolicyFormState) => OfferPolicyFormState) => {
      setSaveSuccessMessage(null);
      setSaveError(null);
      setFieldErrors({});
      setForm((prev) => (prev ? updater(prev) : prev));
    },
    []
  );

  const handleToggleIntent = useCallback(
    (intent: RetentionOfferIntent) => {
      updateForm((prev) => {
        const exists = prev.allowed_intents.includes(intent);
        const nextIntents = exists
          ? prev.allowed_intents.filter((item) => item !== intent)
          : [...prev.allowed_intents, intent];
        return {
          ...prev,
          allowed_intents: nextIntents,
        };
      });
    },
    [updateForm]
  );

  const handleDiscard = useCallback(() => {
    if (!savedForm) {
      return;
    }
    setForm(savedForm);
    setFieldErrors({});
    setSaveError(null);
    setSaveSuccessMessage(null);
  }, [savedForm]);

  const handleSubmit = useCallback(
    async (e: React.FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      if (!form || !isDirty || isSaving) {
        return;
      }

      const validation = validateAndBuildPolicyPayload(form);
      if (!validation.success || !validation.payload) {
        setFieldErrors(validation.fieldErrors);
        setSaveError(validation.summaryError);
        setSaveSuccessMessage(null);
        return;
      }

      setIsSaving(true);
      setSaveError(null);
      setSaveSuccessMessage(null);
      setFieldErrors({});

      try {
        const res = await fetch("/api/portal/tenant", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(validation.payload),
          cache: "no-store",
        });

        const payload: unknown = await res.json().catch(() => null);
        if (!res.ok) {
          setSaveError(extractFastApiError(payload));
          return;
        }

        const updatedTenant = payload as PortalTenantResponse;
        const normalized = formStateFromTenant(updatedTenant);
        setSavedForm(normalized);
        setForm(normalized);
        setSaveSuccessMessage("Policy saved");
        await refreshWorkspace();
      } catch {
        setSaveError("Network error while saving offer policy.");
      } finally {
        setIsSaving(false);
      }
    },
    [form, isDirty, isSaving, refreshWorkspace]
  );

  if (isLoading) {
    return <EditorSkeleton />;
  }

  if (loadError || !form || !savedForm) {
    return (
      <div className="rounded-xl border border-red-500/30 bg-red-950/25 p-6 space-y-4 max-w-lg">
        <div className="flex items-center gap-2 text-xs font-medium text-red-300">
          <AlertCircle className="h-4 w-4 text-red-400 shrink-0" />
          <span>Unable to load offer policy settings</span>
        </div>
        <p className="text-xs text-[#8B95B0] leading-relaxed">
          {loadError ?? "Tenant configuration unavailable."}
        </p>
        <button
          type="button"
          onClick={handleRetryLoad}
          className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-white px-3.5 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  const downsellEnabledWithoutPrice =
    form.allowed_intents.includes("OFFER_DOWNSELL") &&
    !form.lite_price_id.trim();

  const pauseDisabledByZero =
    form.allowed_intents.includes("OFFER_PAUSE") && form.pause_max_months === 0;

  const discountDisabledByZero =
    form.allowed_intents.includes("OFFER_DISCOUNT") &&
    (form.discount_max_percent < 5 || form.discount_max_months === 0);

  const trialDisabledByZero =
    form.allowed_intents.includes("OFFER_TRIAL_EXTENSION") &&
    form.trial_max_days === 0;

  const trimmedLiteName = form.lite_plan_name.trim();
  const trimmedLitePriceId = form.lite_price_id.trim();
  const trimmedOnboardingUrl = form.onboarding_url.trim();
  const parsedLitePriceNumber = form.lite_plan_price_usd.trim()
    ? Number(form.lite_plan_price_usd.trim())
    : null;

  return (
    <form
      onSubmit={(e) => void handleSubmit(e)}
      className="space-y-6"
      noValidate
    >
      {/* Top Status & Save Bar */}
      <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 px-5 py-4 flex flex-wrap items-center justify-between gap-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
        <div className="space-y-1">
          <div className="flex items-center gap-2.5">
            <h2 className="text-sm font-medium tracking-[-0.01em] text-[#F8FAFC]">
              AI Retention Policy &amp; Guardrails
            </h2>
            {isDirty ? (
              <span className="inline-flex items-center rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 font-mono text-[10px] text-amber-300">
                Unsaved changes
              </span>
            ) : (
              <span className="inline-flex items-center rounded-full border border-[#4C78FF]/35 bg-[#1B348A]/40 px-2.5 py-0.5 font-mono text-[10px] text-[#9BB8FF]">
                Synced with server
              </span>
            )}
          </div>
          <p className="text-xs text-[#8B95B0]">
            Bounds are enforced deterministically on every session turn before
            any Stripe action runs.
          </p>
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          {isDirty && (
            <button
              type="button"
              onClick={handleDiscard}
              disabled={isSaving}
              className="inline-flex items-center gap-1.5 h-9 rounded-lg border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>Discard</span>
            </button>
          )}
          <button
            type="submit"
            disabled={!isDirty || isSaving}
            className="inline-flex items-center gap-1.5 h-9 rounded-lg bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
          >
            {isSaving ? "Saving..." : "Save Policy"}
          </button>
        </div>
      </div>

      {/* Inline Save Confirmation / Error Banners */}
      {saveSuccessMessage && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 flex items-center gap-2.5 text-xs text-emerald-200">
          <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
          <span className="font-medium">{saveSuccessMessage}</span>
          <span className="text-emerald-300/80">
            — Live sessions now route against your updated rules.
          </span>
        </div>
      )}

      {saveError && (
        <div className="rounded-xl border border-red-500/30 bg-red-950/30 px-4 py-3 flex items-start gap-2.5 text-xs text-red-200">
          <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
          <span>{saveError}</span>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left Configuration Cards */}
        <div className="lg:col-span-8 space-y-6">
          {/* Card 1: Allowed Offers & Alternative Offer Toggle */}
          <section className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 sm:p-6 space-y-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
            <div className="space-y-1">
              <h3 className="text-sm font-medium text-[#F8FAFC]">
                1. Enabled Retention Offers
              </h3>
              <p className="text-xs text-[#8B95B0]">
                Choose which billing saves Gemini is permitted to present.
                Standard cancellation always remains available as fallback.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {RETENTION_INTENT_OPTIONS.map((intent) => {
                const meta = INTENT_METADATA[intent];
                const Icon = meta.icon;
                const enabled = form.allowed_intents.includes(intent);
                return (
                  <button
                    key={intent}
                    type="button"
                    role="switch"
                    aria-checked={enabled}
                    onClick={() => handleToggleIntent(intent)}
                    className={`text-left rounded-xl border p-4 transition-colors cursor-pointer ${
                      enabled
                        ? "border-[#3B66FF]/45 bg-[#090F22]/90 hover:bg-[#0D1530]/90"
                        : "border-white/[0.06] bg-[#050814]/70 opacity-70 hover:opacity-100 hover:border-white/[0.12]"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex items-center gap-2 min-w-0">
                        <Icon
                          className={`h-4 w-4 shrink-0 ${
                            enabled ? "text-[#7EA6FF]" : "text-[#8B95B0]"
                          }`}
                        />
                        <span className="text-xs font-medium text-[#F8FAFC] truncate">
                          {meta.label}
                        </span>
                      </div>
                      <span
                        className={`inline-flex h-5 w-5 items-center justify-center rounded-md border shrink-0 ${
                          enabled
                            ? "border-[#4C78FF]/50 bg-[#1B348A]/60 text-[#9BB8FF]"
                            : "border-white/[0.10] bg-[#050814] text-transparent"
                        }`}
                      >
                        {enabled && <Check className="h-3 w-3" />}
                      </span>
                    </div>
                    <p className="text-[11px] text-[#8B95B0] leading-relaxed mt-2">
                      {meta.description}
                    </p>
                  </button>
                );
              })}
            </div>

            {(downsellEnabledWithoutPrice ||
              pauseDisabledByZero ||
              discountDisabledByZero ||
              trialDisabledByZero) && (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 space-y-1 text-[11px] text-amber-200/90">
                {downsellEnabledWithoutPrice && (
                  <p>
                    • Lite Plan Downgrade is toggled on, but requires a valid{" "}
                    <span className="font-mono">lite_price_id</span> below to
                    activate.
                  </p>
                )}
                {pauseDisabledByZero && (
                  <p>
                    • Subscription Pause is toggled on, but{" "}
                    <span className="font-mono">pause.max_months</span> is{" "}
                    <span className="font-mono">0</span> (pauses will not be
                    offered).
                  </p>
                )}
                {discountDisabledByZero && (
                  <p>
                    • Retention Discount is toggled on, but requires at least{" "}
                    <span className="font-mono">5%</span> and{" "}
                    <span className="font-mono">1 month</span> to activate.
                  </p>
                )}
                {trialDisabledByZero && (
                  <p>
                    • Trial Extension is toggled on, but{" "}
                    <span className="font-mono">trial_extension.max_days</span>{" "}
                    is <span className="font-mono">0</span> (extensions disabled).
                  </p>
                )}
              </div>
            )}

            <div className="pt-3 border-t border-white/[0.07] flex items-center justify-between gap-4">
              <div className="space-y-0.5">
                <div className="flex items-center gap-2 text-xs font-medium text-[#F8FAFC]">
                  <Layers className="h-3.5 w-3.5 text-[#7EA6FF]" />
                  <span>Allow Bounded Alternative Offer</span>
                </div>
                <p className="text-[11px] text-[#8B95B0]">
                  Present at most 1 secondary offer alongside the primary offer
                  (never shown on hard cancel).
                </p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={form.allow_alternative_offer}
                aria-label="Allow bounded alternative offer"
                onClick={() =>
                  updateForm((prev) => ({
                    ...prev,
                    allow_alternative_offer: !prev.allow_alternative_offer,
                  }))
                }
                className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors cursor-pointer ${
                  form.allow_alternative_offer
                    ? "border-[#5A7BFF]/60 bg-[#2548FF]"
                    : "border-white/15 bg-[#050814]"
                }`}
              >
                <span
                  className={`inline-block h-4 w-4 rounded-full transition-transform ${
                    form.allow_alternative_offer
                      ? "translate-x-5.5 bg-white"
                      : "translate-x-1 bg-[#8B95B0]"
                  }`}
                />
              </button>
            </div>
          </section>

          {/* Card 2: Pause & Discount Ceilings */}
          <section className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 sm:p-6 space-y-6 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
            <div className="space-y-1">
              <h3 className="text-sm font-medium text-[#F8FAFC]">
                2. Concession Caps (Pause &amp; Discount)
              </h3>
              <p className="text-xs text-[#8B95B0]">
                Set hard upper ceilings enforced by the Python policy router.
                Gemini can never exceed these bounds.
              </p>
            </div>

            {/* Pause Max Months */}
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="pause_max_months"
                  className="text-xs font-medium text-slate-200"
                >
                  Pause Max Duration (Months)
                </label>
                <span className="rounded-md border border-white/[0.08] bg-[#050814] px-2.5 py-0.5 font-mono text-xs text-[#F8FAFC] tabular-nums">
                  {form.pause_max_months === 0
                    ? "0 mo (Disabled)"
                    : `${form.pause_max_months} mo`}
                </span>
              </div>
              <input
                id="pause_max_months"
                type="range"
                min={0}
                max={3}
                step={1}
                value={form.pause_max_months}
                onChange={(e) =>
                  updateForm((prev) => ({
                    ...prev,
                    pause_max_months: clampInt(e.target.value, 0, 3),
                  }))
                }
                className="w-full accent-[#3B66FF] cursor-pointer"
              />
              <div className="flex justify-between font-mono text-[10px] text-[#8B95B0] tabular-nums">
                <span>0 (Off)</span>
                <span>1 mo</span>
                <span>2 mo</span>
                <span>3 mo (V1 Max)</span>
              </div>
              <FieldErrorText
                message={fieldErrors["offer_policy.pause.max_months"]}
              />
            </div>

            {/* Discount Max Percent */}
            <div className="pt-4 border-t border-white/[0.07] space-y-3">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="discount_max_percent"
                  className="text-xs font-medium text-slate-200"
                >
                  Discount Max Percentage
                </label>
                <span className="rounded-md border border-white/[0.08] bg-[#050814] px-2.5 py-0.5 font-mono text-xs text-[#F8FAFC] tabular-nums">
                  {form.discount_max_percent === 0
                    ? "0% (Disabled)"
                    : `${form.discount_max_percent}% off`}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {DISCOUNT_PRESETS.map((preset) => {
                  const selected = form.discount_max_percent === preset;
                  return (
                    <button
                      key={preset}
                      type="button"
                      onClick={() =>
                        updateForm((prev) => ({
                          ...prev,
                          discount_max_percent: preset,
                        }))
                      }
                      className={`rounded-lg border px-2.5 py-1 font-mono text-[11px] tabular-nums transition-colors cursor-pointer ${
                        selected
                          ? "border-[#5A7BFF]/50 bg-[#2548FF] text-white font-medium"
                          : "border-white/10 bg-white/[0.04] text-slate-200 hover:bg-white/[0.08]"
                      }`}
                    >
                      {preset === 0 ? "0% (Off)" : `${preset}%`}
                    </button>
                  );
                })}
                <div className="ml-auto flex items-center gap-1.5">
                  <span className="text-[11px] text-[#8B95B0]">Custom:</span>
                  <input
                    id="discount_max_percent"
                    type="number"
                    min={0}
                    max={50}
                    step={1}
                    value={form.discount_max_percent}
                    onChange={(e) =>
                      updateForm((prev) => ({
                        ...prev,
                        discount_max_percent: clampInt(e.target.value, 0, 50),
                      }))
                    }
                    className="w-20 h-8 rounded-lg border border-white/[0.10] bg-[#050814] px-2.5 font-mono text-xs text-slate-100 tabular-nums focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
                  />
                </div>
              </div>
              <p className="text-[11px] text-[#8B95B0]">
                Allowed values: <span className="font-mono">0%</span> (disabled)
                or <span className="font-mono">5%–50%</span>. Accounts inactive
                for more than 14 days never receive discounts.
              </p>
              <FieldErrorText
                message={fieldErrors["offer_policy.discount.max_percent"]}
              />
            </div>

            {/* Discount Max Months */}
            <div className="pt-4 border-t border-white/[0.07] space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="discount_max_months"
                  className="text-xs font-medium text-slate-200"
                >
                  Discount Max Duration (Months)
                </label>
                <span className="rounded-md border border-white/[0.08] bg-[#050814] px-2.5 py-0.5 font-mono text-xs text-[#F8FAFC] tabular-nums">
                  {form.discount_max_months === 0
                    ? "0 mo (Disabled)"
                    : `${form.discount_max_months} mo`}
                </span>
              </div>
              <input
                id="discount_max_months"
                type="range"
                min={0}
                max={6}
                step={1}
                value={form.discount_max_months}
                onChange={(e) =>
                  updateForm((prev) => ({
                    ...prev,
                    discount_max_months: clampInt(e.target.value, 0, 6),
                  }))
                }
                className="w-full accent-[#3B66FF] cursor-pointer"
              />
              <div className="flex justify-between font-mono text-[10px] text-[#8B95B0] tabular-nums">
                <span>0 (Off)</span>
                <span>1 mo</span>
                <span>2 mo</span>
                <span>3 mo</span>
                <span>4 mo</span>
                <span>5 mo</span>
                <span>6 mo (Max)</span>
              </div>
              <FieldErrorText
                message={fieldErrors["offer_policy.discount.max_months"]}
              />
            </div>
          </section>

          {/* Card 3: Lite Plan Downsell Configuration */}
          <section className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 sm:p-6 space-y-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
            <div className="space-y-1">
              <h3 className="text-sm font-medium text-[#F8FAFC]">
                3. Lite Plan Downsell Target
              </h3>
              <p className="text-xs text-[#8B95B0]">
                Authoritative pricing and Stripe Price ID stored on your
                tenant record. Gemini output never overrides these values.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5 sm:col-span-2">
                <label
                  htmlFor="lite_price_id"
                  className="block text-xs font-medium text-slate-200"
                >
                  Stripe Lite Price ID
                </label>
                <input
                  id="lite_price_id"
                  type="text"
                  maxLength={255}
                  value={form.lite_price_id}
                  onChange={(e) =>
                    updateForm((prev) => ({
                      ...prev,
                      lite_price_id: e.target.value,
                    }))
                  }
                  placeholder="price_1Qx... (leave blank to disable downsell)"
                  className="w-full h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 font-mono text-xs text-slate-100 placeholder:text-[#8B95B0]/60 focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
                />
                <FieldErrorText message={fieldErrors["lite_price_id"]} />
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="lite_plan_name"
                  className="block text-xs font-medium text-slate-200"
                >
                  Lite Plan Display Name
                </label>
                <input
                  id="lite_plan_name"
                  type="text"
                  maxLength={100}
                  value={form.lite_plan_name}
                  onChange={(e) =>
                    updateForm((prev) => ({
                      ...prev,
                      lite_plan_name: e.target.value,
                    }))
                  }
                  placeholder="Starter Lite"
                  className="w-full h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 text-xs text-slate-100 placeholder:text-[#8B95B0]/60 focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
                />
                <FieldErrorText message={fieldErrors["lite_plan_name"]} />
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="lite_plan_price_usd"
                  className="block text-xs font-medium text-slate-200"
                >
                  Monthly Price (USD)
                </label>
                <input
                  id="lite_plan_price_usd"
                  type="number"
                  min={0}
                  max={100000}
                  step="0.01"
                  value={form.lite_plan_price_usd}
                  onChange={(e) =>
                    updateForm((prev) => ({
                      ...prev,
                      lite_plan_price_usd: e.target.value,
                    }))
                  }
                  placeholder="19.00"
                  className="w-full h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 font-mono text-xs text-slate-100 tabular-nums placeholder:text-[#8B95B0]/60 focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
                />
                <FieldErrorText message={fieldErrors["lite_plan_price_usd"]} />
              </div>
            </div>
          </section>

          {/* Card 4: Trial Extension & Onboarding Help URL */}
          <section className="rounded-xl border border-white/[0.08] bg-[#080C1B]/85 p-5 sm:p-6 space-y-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
            <div className="space-y-1">
              <h3 className="text-sm font-medium text-[#F8FAFC]">
                4. Trial Extension &amp; Setup Onboarding URL
              </h3>
              <p className="text-xs text-[#8B95B0]">
                Bounds for extending active trials when a subscriber hits a
                setup blocker during evaluation.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label
                  htmlFor="trial_min_days"
                  className="block text-xs font-medium text-slate-200"
                >
                  Minimum Extension (Days)
                </label>
                <input
                  id="trial_min_days"
                  type="number"
                  min={7}
                  max={30}
                  step={1}
                  value={form.trial_min_days}
                  onChange={(e) =>
                    updateForm((prev) => ({
                      ...prev,
                      trial_min_days: clampInt(e.target.value, 7, 30),
                    }))
                  }
                  className="w-full h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 font-mono text-xs text-slate-100 tabular-nums focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
                />
                <p className="text-[11px] text-[#8B95B0]">
                  Minimum allowed by backend: <span className="font-mono">7</span>{" "}
                  days (max <span className="font-mono">30</span>).
                </p>
                <FieldErrorText
                  message={fieldErrors["offer_policy.trial_extension.min_days"]}
                />
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="trial_max_days"
                  className="block text-xs font-medium text-slate-200"
                >
                  Maximum Extension (Days)
                </label>
                <input
                  id="trial_max_days"
                  type="number"
                  min={0}
                  max={30}
                  step={1}
                  value={form.trial_max_days}
                  onChange={(e) =>
                    updateForm((prev) => ({
                      ...prev,
                      trial_max_days: clampInt(e.target.value, 0, 30),
                    }))
                  }
                  className="w-full h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 font-mono text-xs text-slate-100 tabular-nums focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
                />
                <p className="text-[11px] text-[#8B95B0]">
                  Use <span className="font-mono">0</span> to disable, or{" "}
                  <span className="font-mono">{form.trial_min_days}–30</span>{" "}
                  days.
                </p>
                <FieldErrorText
                  message={
                    fieldErrors["offer_policy.trial_extension.max_days"] ??
                    fieldErrors["offer_policy.trial_extension"]
                  }
                />
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <label
                  htmlFor="onboarding_url"
                  className="block text-xs font-medium text-slate-200"
                >
                  Setup Guide / Calendar Booking URL
                </label>
                <input
                  id="onboarding_url"
                  type="url"
                  maxLength={500}
                  value={form.onboarding_url}
                  onChange={(e) =>
                    updateForm((prev) => ({
                      ...prev,
                      onboarding_url: e.target.value,
                    }))
                  }
                  placeholder="https://cal.com/your-team/onboarding"
                  className="w-full h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 font-mono text-xs text-slate-100 placeholder:text-[#8B95B0]/60 focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
                />
                <p className="text-[11px] text-[#8B95B0]">
                  Optional <span className="font-mono">https://</span> link
                  attached to trial extension offer cards.
                </p>
                <FieldErrorText message={fieldErrors["onboarding_url"]} />
              </div>
            </div>
          </section>
        </div>

        {/* Right Column: Live AI Guardrail Preview */}
        <aside className="lg:col-span-4 lg:sticky lg:top-20 space-y-4">
          <div className="rounded-xl border border-white/[0.08] bg-[#080C1B]/90 p-5 space-y-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-1">
                <div className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#9BB8FF]">
                  <Sparkles className="h-3.5 w-3.5 text-[#7EA6FF]" />
                  <span>Live AI Guardrail Preview</span>
                </div>
                <p className="text-[11px] text-[#8B95B0]">
                  Effective runtime bounds for incoming cancel sessions.
                </p>
              </div>
              <span className="rounded-md border border-[#4C78FF]/35 bg-[#1B348A]/40 px-2 py-0.5 font-mono text-[11px] text-[#9BB8FF] tabular-nums shrink-0">
                {effectiveIntents.length}/4 Active
              </span>
            </div>

            <div className="space-y-3 text-xs">
              <div className="rounded-xl border border-white/[0.08] bg-[#050814]/80 p-3.5 space-y-1">
                <div className="text-[11px] text-[#8B95B0]">Max AI Discount</div>
                <div className="font-medium text-[#F8FAFC] tabular-nums">
                  {effectiveIntents.includes("OFFER_DISCOUNT")
                    ? `Up to ${form.discount_max_percent}% off · ${form.discount_max_months} mo`
                    : "Disabled"}
                </div>
                <div className="text-[11px] text-[#8B95B0]">
                  Never offered when inactive &gt; 14 days
                </div>
              </div>

              <div className="rounded-xl border border-white/[0.08] bg-[#050814]/80 p-3.5 space-y-1">
                <div className="text-[11px] text-[#8B95B0]">
                  Pause Eligibility
                </div>
                <div className="font-medium text-[#F8FAFC] tabular-nums">
                  {effectiveIntents.includes("OFFER_PAUSE")
                    ? `Up to ${form.pause_max_months} month${form.pause_max_months === 1 ? "" : "s"}`
                    : "Disabled"}
                </div>
                <div className="text-[11px] text-[#8B95B0]">
                  Uses Stripe pause_collection (void invoices)
                </div>
              </div>

              <div className="rounded-xl border border-white/[0.08] bg-[#050814]/80 p-3.5 space-y-1">
                <div className="text-[11px] text-[#8B95B0]">
                  Downsell Plan Target
                </div>
                <div className="font-medium text-[#F8FAFC]">
                  {effectiveIntents.includes("OFFER_DOWNSELL")
                    ? `${trimmedLiteName || "Lite Plan"}${
                        parsedLitePriceNumber !== null &&
                        Number.isFinite(parsedLitePriceNumber)
                          ? ` ($${parsedLitePriceNumber.toFixed(2)}/mo)`
                          : ""
                      }`
                    : "Disabled"}
                </div>
                <div className="font-mono text-[10px] text-[#8B95B0] truncate">
                  {trimmedLitePriceId || "No lite_price_id configured"}
                </div>
              </div>

              <div className="rounded-xl border border-white/[0.08] bg-[#050814]/80 p-3.5 space-y-1">
                <div className="text-[11px] text-[#8B95B0]">
                  Trial Extension Window
                </div>
                <div className="font-medium text-[#F8FAFC] tabular-nums">
                  {effectiveIntents.includes("OFFER_TRIAL_EXTENSION")
                    ? `${form.trial_min_days}–${form.trial_max_days} days`
                    : "Disabled"}
                </div>
                {trimmedOnboardingUrl ? (
                  <div className="inline-flex items-center gap-1 text-[11px] text-[#9BB8FF] max-w-full truncate">
                    <ExternalLink className="h-3 w-3 shrink-0" />
                    <span className="truncate font-mono">
                      {trimmedOnboardingUrl}
                    </span>
                  </div>
                ) : (
                  <div className="text-[11px] text-[#8B95B0]">
                    No onboarding URL attached
                  </div>
                )}
              </div>
            </div>

            <div className="pt-3 border-t border-white/[0.07] space-y-2">
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-[#8B95B0]">Offer choice mode</span>
                <span className="font-mono text-[#F8FAFC]">
                  {form.allow_alternative_offer
                    ? "Primary + 1 alt"
                    : "Single offer"}
                </span>
              </div>

              <div className="flex items-center justify-between text-[11px]">
                <span className="text-[#8B95B0]">Schema validation</span>
                {liveValidation?.success ? (
                  <span className="inline-flex items-center gap-1 font-mono text-emerald-300">
                    <ShieldCheck className="h-3.5 w-3.5" />
                    Valid
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 font-mono text-red-400">
                    <AlertCircle className="h-3.5 w-3.5" />
                    Needs review
                  </span>
                )}
              </div>
            </div>
          </div>
        </aside>
      </div>
    </form>
  );
}
