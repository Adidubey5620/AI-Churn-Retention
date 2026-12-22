"use client";

import {
  AlertCircle,
  CheckCircle2,
  FlaskConical,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import React, { useCallback, useEffect, useRef, useState } from "react";
import type {
  PortalPreviewChatRequest,
  PortalPreviewChatResponse,
  PortalPreviewStartRequest,
  PortalPreviewStartResponse,
  PreviewCustomerContext,
  PreviewHistoryTurn,
} from "@/lib/portal-types";
import type {
  ChurnIntent,
  IntentClassification,
  SuggestedAction,
} from "@/types/api";

export interface LivePreviewModalProps {
  isOpen: boolean;
  onClose: () => void;
  companyName: string;
}

interface PreviewPreset {
  id: string;
  label: string;
  subtitle: string;
  context: PreviewCustomerContext;
}

const PREVIEW_PRESETS: readonly PreviewPreset[] = [
  {
    id: "active-pro",
    label: "Active · Pro Plan",
    subtitle: "$99/mo · 2d inactive",
    context: {
      tier: "Pro Plan",
      monthly_spend_usd: 99,
      days_inactive: 2,
      subscription_status: "active",
    },
  },
  {
    id: "inactive-growth",
    label: "Inactive · Growth",
    subtitle: "$249/mo · 21d inactive",
    context: {
      tier: "Growth",
      monthly_spend_usd: 249,
      days_inactive: 21,
      subscription_status: "active",
    },
  },
  {
    id: "trialing-starter",
    label: "Trialing · Starter",
    subtitle: "$49/mo · 5d inactive",
    context: {
      tier: "Starter",
      monthly_spend_usd: 49,
      days_inactive: 5,
      subscription_status: "trialing",
    },
  },
];

const QUICK_SAMPLE_PROMPTS: readonly string[] = [
  "The price is too expensive right now.",
  "I need to take a break for a few weeks.",
  "We are only using a small part of our plan.",
  "Still stuck setting up our integration.",
];

const MAX_HISTORY_TURNS = 20;

function extractApiError(payload: unknown): string {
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
  return "Preview request failed. Please retry.";
}

function formatActionHeadline(
  intent: ChurnIntent,
  action: SuggestedAction
): string {
  switch (intent) {
    case "OFFER_PAUSE": {
      const mo = action.pause_duration_months ?? 1;
      return `Pause subscription for ${mo} month${mo === 1 ? "" : "s"}`;
    }
    case "OFFER_DISCOUNT": {
      const pct = action.discount_percent ?? 20;
      const mo = action.discount_duration_months ?? 1;
      return `${pct}% discount for ${mo} month${mo === 1 ? "" : "s"}`;
    }
    case "OFFER_DOWNSELL": {
      const name = action.target_plan_name ?? "Lite Plan";
      const price =
        action.target_plan_price_usd !== null &&
        action.target_plan_price_usd !== undefined
          ? ` ($${action.target_plan_price_usd.toFixed(2)}/mo)`
          : "";
      return `Switch to ${name}${price}`;
    }
    case "OFFER_TRIAL_EXTENSION": {
      const days = action.trial_extension_days ?? 7;
      return `Extend trial by ${days} days`;
    }
    case "PROCESS_CANCEL":
    default:
      return "Proceed with standard cancellation";
  }
}

export function LivePreviewModal({
  isOpen,
  onClose,
  companyName,
}: LivePreviewModalProps): React.JSX.Element | null {
  const [selectedPresetId, setSelectedPresetId] = useState<string>(
    PREVIEW_PRESETS[0]?.id ?? "active-pro"
  );
  const [simulatedCustomer, setSimulatedCustomer] =
    useState<PreviewCustomerContext>(
      PREVIEW_PRESETS[0]?.context ?? {
        tier: "Pro Plan",
        monthly_spend_usd: 99,
        days_inactive: 2,
        subscription_status: "active",
      }
    );
  const [activePolicySummary, setActivePolicySummary] = useState<string[]>([]);
  const [messages, setMessages] = useState<PreviewHistoryTurn[]>([]);
  const [inputText, setInputText] = useState<string>("");
  const [detectedReason, setDetectedReason] = useState<string | null>(null);
  const [offer, setOffer] = useState<IntentClassification | null>(null);
  const [canAcceptSimulated, setCanAcceptSimulated] = useState<boolean>(false);
  const [sandboxNotice, setSandboxNotice] = useState<string>(
    "Sandbox preview — no Stripe subscription changes, database rows, or install events are recorded."
  );
  const [acceptedSandboxIntent, setAcceptedSandboxIntent] =
    useState<ChurnIntent | null>(null);

  const [isStarting, setIsStarting] = useState<boolean>(false);
  const [isSending, setIsSending] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  const startPreviewSession = useCallback(
    async (ctx: PreviewCustomerContext) => {
      setIsStarting(true);
      setErrorMessage(null);
      setDetectedReason(null);
      setOffer(null);
      setCanAcceptSimulated(false);
      setAcceptedSandboxIntent(null);

      const reqBody: PortalPreviewStartRequest = {
        tier: ctx.tier,
        monthly_spend_usd: ctx.monthly_spend_usd,
        days_inactive: ctx.days_inactive,
        subscription_status: ctx.subscription_status,
      };

      try {
        const res = await fetch("/api/portal/preview/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(reqBody),
          cache: "no-store",
        });
        const payload: unknown = await res.json().catch(() => null);
        if (!res.ok) {
          setErrorMessage(extractApiError(payload));
          return;
        }
        const data = payload as PortalPreviewStartResponse;
        setActivePolicySummary(data.active_policy_summary);
        setSimulatedCustomer(data.simulated_customer);
        setMessages([{ role: "assistant", content: data.opening_message }]);
      } catch {
        setErrorMessage("Network error while starting sandbox preview.");
      } finally {
        setIsStarting(false);
      }
    },
    []
  );

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const defaultPreset = PREVIEW_PRESETS[0];
    if (!defaultPreset) {
      return;
    }
    const timer = window.setTimeout(() => {
      setSelectedPresetId(defaultPreset.id);
      void startPreviewSession(defaultPreset.context);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [isOpen, startPreviewSession]);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, offer, acceptedSandboxIntent]);

  const handleSelectPreset = useCallback(
    (preset: PreviewPreset) => {
      setSelectedPresetId(preset.id);
      void startPreviewSession(preset.context);
    },
    [startPreviewSession]
  );

  const handleSendMessage = useCallback(
    async (rawMessage: string) => {
      const trimmed = rawMessage.trim();
      if (!trimmed || isSending || isStarting) {
        return;
      }

      const historySnapshot = messages.slice(-MAX_HISTORY_TURNS);
      setMessages((prev) => [...prev, { role: "user", content: trimmed }]);
      setInputText("");
      setIsSending(true);
      setErrorMessage(null);

      const reqBody: PortalPreviewChatRequest = {
        message: trimmed,
        history: historySnapshot,
        tier: simulatedCustomer.tier,
        monthly_spend_usd: simulatedCustomer.monthly_spend_usd,
        days_inactive: simulatedCustomer.days_inactive,
        subscription_status: simulatedCustomer.subscription_status,
      };

      try {
        const res = await fetch("/api/portal/preview/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(reqBody),
          cache: "no-store",
        });
        const payload: unknown = await res.json().catch(() => null);
        if (!res.ok) {
          setErrorMessage(extractApiError(payload));
          return;
        }
        const data = payload as PortalPreviewChatResponse;
        setMessages((prev) => [
          ...prev,
          { role: "assistant", content: data.reply },
        ]);
        setDetectedReason(data.detected_reason);
        setOffer(data.offer);
        setCanAcceptSimulated(data.can_accept_simulated);
        setSandboxNotice(data.sandbox_notice);
        setAcceptedSandboxIntent(null);
      } catch {
        setErrorMessage("Network error while sending sandbox preview message.");
      } finally {
        setIsSending(false);
      }
    },
    [isSending, isStarting, messages, simulatedCustomer]
  );

  if (!isOpen) {
    return null;
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Live retention modal sandbox preview"
      className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5 bg-black/80 backdrop-blur-xs"
    >
      <div
        role="presentation"
        onClick={onClose}
        className="fixed inset-0"
      />
      <div className="relative z-10 w-full max-w-2xl h-[min(760px,calc(100dvh-24px))] rounded-2xl border border-white/[0.10] bg-[#080C1B] flex flex-col overflow-hidden shadow-[inset_0_1px_0_rgba(255,255,255,0.08),0_28px_90px_-20px_rgba(0,0,0,0.95)]">
        {/* Header */}
        <div className="px-5 py-4 border-b border-white/[0.07] bg-[#050814]/95 flex items-start justify-between gap-4 shrink-0">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 font-mono text-[10px] text-amber-300">
                <FlaskConical className="h-3 w-3" />
                <span>Sandbox Preview</span>
              </span>
              <span className="font-mono text-[11px] text-[#8B95B0] truncate">
                {companyName}
              </span>
            </div>
            <h2 className="text-sm font-medium tracking-[-0.01em] text-[#F8FAFC]">
              Preview Live Retention Modal &amp; Policy Guardrails
            </h2>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => void startPreviewSession(simulatedCustomer)}
              disabled={isStarting || isSending}
              className="inline-flex items-center gap-1.5 h-8 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 text-[11px] font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
            >
              <RefreshCw
                className={`h-3 w-3 ${isStarting ? "animate-spin" : ""}`}
              />
              <span>Reset</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close preview"
              className="rounded-lg p-1.5 text-[#8B95B0] hover:bg-white/[0.06] hover:text-[#F8FAFC] transition-colors cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Simulated Customer Presets + Active Policy Strip */}
        <div className="px-5 py-3 border-b border-white/[0.07] bg-[#060914] space-y-2.5 shrink-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[10px] uppercase tracking-wider text-[#8B95B0] mr-1">
              Customer Preset:
            </span>
            {PREVIEW_PRESETS.map((preset) => {
              const active = selectedPresetId === preset.id;
              return (
                <button
                  key={preset.id}
                  type="button"
                  disabled={isStarting || isSending}
                  onClick={() => handleSelectPreset(preset)}
                  className={`rounded-lg border px-2.5 py-1 text-left transition-colors cursor-pointer ${
                    active
                      ? "border-[#5A7BFF]/50 bg-[#2548FF] text-white"
                      : "border-white/[0.08] bg-[#090F22]/75 text-slate-200 hover:border-[#3B66FF]/40 hover:bg-[#0D1530]/80"
                  }`}
                >
                  <div className="text-[11px] font-medium leading-tight">
                    {preset.label}
                  </div>
                  <div
                    className={`font-mono text-[10px] tabular-nums ${
                      active ? "text-white/80" : "text-[#8B95B0]"
                    }`}
                  >
                    {preset.subtitle}
                  </div>
                </button>
              );
            })}
          </div>

          {activePolicySummary.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              {activePolicySummary.map((item) => (
                <span
                  key={item}
                  className="inline-flex items-center gap-1 rounded-md border border-white/[0.08] bg-[#050814] px-2 py-0.5 font-mono text-[10px] text-[#8B95B0]"
                >
                  <ShieldCheck className="h-2.5 w-2.5 text-[#7EA6FF] shrink-0" />
                  <span>{item}</span>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Transcript & Policy Offer Card */}
        <div className="flex-1 min-h-0 overflow-y-auto px-5 py-4 space-y-4">
          {errorMessage && (
            <div className="rounded-xl border border-red-500/30 bg-red-950/30 px-3.5 py-2.5 flex items-start gap-2 text-xs text-red-200">
              <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
              <span>{errorMessage}</span>
            </div>
          )}

          {isStarting && messages.length === 0 ? (
            <div className="space-y-3">
              <div className="h-14 w-3/4 rounded-xl bg-white/[0.06] animate-pulse" />
              <div className="h-10 w-1/2 rounded-xl bg-white/[0.04] animate-pulse" />
            </div>
          ) : (
            messages.map((turn, index) => (
              <div
                key={`${turn.role}-${index}`}
                className={`flex ${
                  turn.role === "user" ? "justify-end" : "justify-start"
                }`}
              >
                <div
                  className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-xs leading-relaxed ${
                    turn.role === "user"
                      ? "bg-white text-[#03040A] font-medium"
                      : "border border-white/[0.08] bg-[#090F22]/85 text-slate-200"
                  }`}
                >
                  {turn.content}
                </div>
              </div>
            ))
          )}

          {isSending && (
            <div className="flex justify-start">
              <div className="rounded-2xl border border-white/[0.08] bg-[#090F22]/85 px-4 py-2.5 text-xs text-[#8B95B0] font-mono">
                Evaluating against {companyName} policy...
              </div>
            </div>
          )}

          {offer && (
            <div className="rounded-xl border border-[#3B66FF]/40 bg-[#090F22]/90 p-4 space-y-3 shadow-[inset_0_1px_0_rgba(126,166,255,0.18)]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#9BB8FF]">
                  <Sparkles className="h-3.5 w-3.5 text-[#7EA6FF]" />
                  <span>{offer.intent}</span>
                </div>
                <div className="flex items-center gap-2">
                  {detectedReason && (
                    <span className="rounded-md border border-white/[0.08] bg-[#050814] px-2 py-0.5 font-mono text-[10px] text-slate-200">
                      Reason: {detectedReason}
                    </span>
                  )}
                  <span className="rounded-md border border-white/[0.08] bg-[#050814] px-2 py-0.5 font-mono text-[10px] text-[#8B95B0] tabular-nums">
                    {Math.round(offer.confidence * 100)}% conf
                  </span>
                </div>
              </div>

              <div className="space-y-1">
                <div className="text-sm font-medium text-[#F8FAFC]">
                  {formatActionHeadline(offer.intent, offer.suggested_action)}
                </div>
                <p className="text-xs text-[#8B95B0] leading-relaxed">
                  {offer.churn_reason_summary}
                </p>
                {offer.suggested_action.onboarding_url && (
                  <p className="font-mono text-[11px] text-[#9BB8FF] truncate">
                    Onboarding link: {offer.suggested_action.onboarding_url}
                  </p>
                )}
              </div>

              {offer.alternative_offer && (
                <div className="rounded-xl border border-white/[0.08] bg-[#050814] px-3 py-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="space-y-0.5">
                    <div className="font-mono text-[10px] text-[#8B95B0]">
                      Alternative · {offer.alternative_offer.intent}
                    </div>
                    <div className="text-xs font-medium text-[#F8FAFC]">
                      {formatActionHeadline(
                        offer.alternative_offer.intent,
                        offer.alternative_offer.suggested_action
                      )}
                    </div>
                  </div>
                  {canAcceptSimulated && !acceptedSandboxIntent && (
                    <button
                      type="button"
                      onClick={() =>
                        setAcceptedSandboxIntent(
                          offer.alternative_offer?.intent ?? null
                        )
                      }
                      className="h-8 rounded-lg border border-white/10 bg-white/[0.04] px-3 text-[11px] font-medium text-slate-200 hover:bg-white/[0.08] transition-colors cursor-pointer"
                    >
                      Accept Alt (Sandbox)
                    </button>
                  )}
                </div>
              )}

              {acceptedSandboxIntent ? (
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 flex items-center gap-2 text-xs text-emerald-200">
                  <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
                  <span>
                    Simulated{" "}
                    <span className="font-mono">{acceptedSandboxIntent}</span>{" "}
                    recorded locally. Zero Stripe calls or ledger entries made.
                  </span>
                </div>
              ) : (
                canAcceptSimulated && (
                  <button
                    type="button"
                    onClick={() => setAcceptedSandboxIntent(offer.intent)}
                    className="inline-flex w-full h-9 items-center justify-center rounded-lg bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
                  >
                    Accept Offer (Sandbox)
                  </button>
                )
              )}
            </div>
          )}

          <div ref={scrollEndRef} />
        </div>

        {/* Footer Sample Chips + Composer */}
        <div className="px-5 py-3.5 border-t border-white/[0.07] bg-[#050814]/95 space-y-2.5 shrink-0">
          <div className="flex flex-wrap gap-1.5">
            {QUICK_SAMPLE_PROMPTS.map((sample) => (
              <button
                key={sample}
                type="button"
                disabled={isSending || isStarting}
                onClick={() => void handleSendMessage(sample)}
                className="rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-slate-200 hover:border-[#3B66FF]/40 hover:bg-[#0D1530]/80 disabled:opacity-50 transition-colors cursor-pointer"
              >
                {sample}
              </button>
            ))}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleSendMessage(inputText);
            }}
            className="flex items-center gap-2"
          >
            <input
              type="text"
              maxLength={2000}
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              placeholder="Type a simulated cancel reason..."
              className="flex-1 h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 text-xs text-slate-100 placeholder:text-[#8B95B0]/60 focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
            />
            <button
              type="submit"
              disabled={!inputText.trim() || isSending || isStarting}
              className="inline-flex items-center gap-1.5 h-10 rounded-lg bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer shrink-0"
            >
              <Send className="h-3.5 w-3.5" />
              <span>Send</span>
            </button>
          </form>

          <p className="font-mono text-[10px] text-[#8B95B0] text-center">
            {sandboxNotice}
          </p>
        </div>
      </div>
    </div>
  );
}
