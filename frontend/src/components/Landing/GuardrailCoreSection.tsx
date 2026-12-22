"use client";

import { ShieldCheck, X } from "lucide-react";
import React, { useState } from "react";

type GuardrailItemKind = "blocked" | "core" | "verified";

interface GuardrailNodeMeta {
  id: string;
  label: string;
  kind: GuardrailItemKind;
  pairedId: string | null;
  badgeText: string;
  description: string;
}

const CORE_ID = "Policy Engine";

const RISKY_INPUTS: readonly GuardrailNodeMeta[] = [
  {
    id: "Prompt Injection",
    label: "Prompt Injection",
    kind: "blocked",
    pairedId: "Max 20% Cap",
    badgeText: "Blocked Input",
    description:
      "User chat text is truncated to 2,000 characters and Gemini's factual reason classification is routed through Python's deterministic offer matrix, so prompt overrides cannot invent unapproved concessions.",
  },
  {
    id: "Spoofed Customer ID",
    label: "Spoofed Customer ID",
    kind: "blocked",
    pairedId: "HMAC Verified",
    badgeText: "Blocked Input",
    description:
      "Embed initialization requires an HMAC-SHA256 customer signature verified via constant-time comparison with a short-lived expiry timestamp before any Stripe lookup runs.",
  },
  {
    id: "Uncapped Discount",
    label: "Uncapped Discount",
    kind: "blocked",
    pairedId: "Lite Downsell",
    badgeText: "Blocked Input",
    description:
      "Post-LLM sanitization clamps every discount percentage and month duration to the tenant's PostgreSQL offer policy ceilings and blocks discounts after 14 days of inactivity.",
  },
  {
    id: "Unverified Save",
    label: "Unverified Save",
    kind: "blocked",
    pairedId: "Ledger Logged",
    badgeText: "Blocked Input",
    description:
      "Revenue recovery is attributed only after a COMPLETED retention outcome and metered strictly when paid Stripe Connect renewal invoices arrive via verified webhooks.",
  },
  {
    id: "Invalid Origin",
    label: "Invalid Origin",
    kind: "blocked",
    pairedId: "Stripe Executed",
    badgeText: "Blocked Input",
    description:
      "Every embed session validates the browser Origin header against the tenant's PostgreSQL allowlist and rejects unauthorized domains with HTTP 403 before starting a session.",
  },
  {
    id: "Expired Token",
    label: "Expired Token",
    kind: "blocked",
    pairedId: "2-Month Pause",
    badgeText: "Blocked Input",
    description:
      "Session start verifies customer signature expiration timestamps in UTC and immediately rejects stale embed payloads so old tokens cannot trigger retention offers.",
  },
];

const CORE_NODE: GuardrailNodeMeta = {
  id: CORE_ID,
  label: CORE_ID,
  kind: "core",
  pairedId: null,
  badgeText: "Deterministic Core",
  description:
    "Python evaluates telemetry, UTC inactivity windows, and tenant PostgreSQL offer policies after Gemini classification to lock allowed actions, caps, and Stripe idempotency keys.",
};

const VERIFIED_OUTPUTS: readonly GuardrailNodeMeta[] = [
  {
    id: "HMAC Verified",
    label: "HMAC Verified",
    kind: "verified",
    pairedId: "Spoofed Customer ID",
    badgeText: "Verified Output",
    description:
      "FastAPI validates customer_signature against the tenant's Fernet-encrypted signing secret using hmac.compare_digest before creating a churn session.",
  },
  {
    id: "Max 20% Cap",
    label: "Max 20% Cap",
    kind: "verified",
    pairedId: "Prompt Injection",
    badgeText: "Verified Output",
    description:
      "Python clamps every coupon percentage and billing-cycle count to the tenant's configured ceiling regardless of what text or numeric value the LLM proposes.",
  },
  {
    id: "2-Month Pause",
    label: "2-Month Pause",
    kind: "verified",
    pairedId: "Expired Token",
    badgeText: "Verified Output",
    description:
      "Inactive subscribers ghosting over 14 days are deterministically routed to a capped Stripe pause_collection schedule instead of margin-eroding discounts.",
  },
  {
    id: "Lite Downsell",
    label: "Lite Downsell",
    kind: "verified",
    pairedId: "Uncapped Discount",
    badgeText: "Verified Output",
    description:
      "Downsell offers override target_plan_name and target_plan_price_usd directly from the tenant's PostgreSQL Lite price configuration rather than trusting LLM strings.",
  },
  {
    id: "Stripe Executed",
    label: "Stripe Executed",
    kind: "verified",
    pairedId: "Invalid Origin",
    badgeText: "Verified Output",
    description:
      "Accepted offers acquire a database row lock and execute Stripe Connect v17 mutations with deterministic idempotency keys, falling back to cancellation only if retries fail.",
  },
  {
    id: "Ledger Logged",
    label: "Ledger Logged",
    kind: "verified",
    pairedId: "Unverified Save",
    badgeText: "Verified Output",
    description:
      "Stripe invoice.payment_succeeded webhook events verified by Stripe-Signature record exact integer-cent commissions using idempotent database constraints up to 3 renewal cycles.",
  },
];

const NODE_BY_ID: ReadonlyMap<string, GuardrailNodeMeta> = new Map(
  [...RISKY_INPUTS, CORE_NODE, ...VERIFIED_OUTPUTS].map((node) => [
    node.id,
    node,
  ])
);

export function GuardrailCoreSection(): React.JSX.Element {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [lastViewedId, setLastViewedId] = useState<string>(CORE_ID);

  const selectedNode = selectedId ? (NODE_BY_ID.get(selectedId) ?? null) : null;
  const displayedNode =
    selectedNode ?? NODE_BY_ID.get(lastViewedId) ?? CORE_NODE;
  const pairedId = selectedNode?.pairedId ?? null;
  const isCoreSelected = selectedId === CORE_ID;
  const isCorePulsed = selectedId !== null && selectedId !== CORE_ID;
  const isDetailOpen = selectedId !== null;

  const handleToggleNode = (id: string): void => {
    if (selectedId === id) {
      setSelectedId(null);
      return;
    }
    setSelectedId(id);
    setLastViewedId(id);
  };

  return (
    <section
      id="guardrails"
      className="relative py-24 sm:py-32 scroll-mt-16 overflow-hidden"
    >
      {/* Subtle Radial Architectural Grid */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,rgba(255,255,255,0.035)_1px,transparent_1px),linear-gradient(to_bottom,rgba(255,255,255,0.035)_1px,transparent_1px)] bg-[size:48px_48px] [mask-image:radial-gradient(ellipse_75%_65%_at_50%_55%,black,transparent)]"
      />

      <div className="relative max-w-6xl mx-auto px-6 space-y-14">
        {/* Centered Header */}
        <div className="max-w-2xl mx-auto text-center space-y-4">
          <div className="inline-flex items-center rounded-full bg-[#1B348A]/45 border border-[#4C78FF]/35 px-3.5 py-1 text-[11px] font-medium tracking-wider uppercase text-[#9BB8FF]">
            Deterministic Safety
          </div>
          <h2 className="text-3xl sm:text-5xl font-normal tracking-[-0.03em] leading-[1.08] text-[#F8FAFC]">
            Every Retention Offer Runs
            <br />
            Inside Hard Guardrails
          </h2>
          <p className="text-sm sm:text-base text-[#8B95B0] leading-relaxed">
            LLMs handle open-text empathy and reason classification. Python
            enforces every concession limit, DB price truth, and Stripe
            idempotency guarantee.
          </p>
        </div>

        {/* Centerpiece Horizontal Guardrail Stream */}
        <div className="relative grid grid-cols-1 lg:grid-cols-12 items-center gap-6 lg:gap-4">
          {/* Left Stream: Risky / Raw Inputs */}
          <div className="lg:col-span-5 flex flex-wrap lg:justify-end justify-center gap-2.5">
            {RISKY_INPUTS.map((item) => {
              const isSelected = selectedId === item.id;
              const isPaired = pairedId === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handleToggleNode(item.id)}
                  aria-pressed={isSelected}
                  className={`rounded-lg border px-3.5 py-2 font-mono text-xs transition-all duration-200 ease-[cubic-bezier(0.34,1.56,0.64,1)] active:scale-[0.97] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-400/70 ${
                    isSelected
                      ? "-translate-y-1 scale-[1.06] border-red-400/75 bg-[#2A0E1A]/95 text-red-100 shadow-[0_10px_28px_-6px_rgba(239,68,68,0.55),inset_0_1px_0_rgba(255,255,255,0.18)]"
                      : isPaired
                        ? "-translate-y-0.5 scale-[1.02] border-red-400/50 bg-[#230C16]/90 text-red-100 shadow-[0_6px_22px_-6px_rgba(239,68,68,0.38),inset_0_1px_0_rgba(255,255,255,0.10)]"
                        : "border-red-500/20 bg-[#180B12]/80 text-red-200/75 shadow-[inset_0_1px_0_rgba(255,255,255,0.03)] hover:-translate-y-0.5 hover:border-red-400/45 hover:text-red-100"
                  }`}
                >
                  {item.label}
                </button>
              );
            })}
          </div>

          {/* Centerpiece Glowing Cobalt Policy Core */}
          <div className="lg:col-span-2 flex items-center justify-center relative py-6">
            {/* Horizontal Connector Hairline Behind Core */}
            <div
              aria-hidden="true"
              className={`hidden lg:block pointer-events-none absolute inset-x-[-40px] top-1/2 -translate-y-1/2 h-px transition-opacity duration-300 ${
                selectedId
                  ? "bg-gradient-to-r from-red-400/55 via-[#7EA6FF] to-[#7EA6FF]/65 opacity-100"
                  : "bg-gradient-to-r from-red-500/25 via-[#4C78FF]/70 to-[#4C78FF]/30 opacity-85"
              }`}
            />
            {/* Core Cobalt Backlight */}
            <div
              aria-hidden="true"
              className={`pointer-events-none absolute h-40 w-40 rounded-full bg-[radial-gradient(circle,rgba(47,91,255,0.6),rgba(29,58,230,0.2)_55%,transparent_75%)] blur-xl transition-all duration-300 ${
                isCorePulsed
                  ? "scale-125 opacity-100 animate-pulse"
                  : isCoreSelected
                    ? "scale-125 opacity-100"
                    : "scale-100 opacity-85"
              }`}
            />

            <button
              type="button"
              onClick={() => handleToggleNode(CORE_ID)}
              aria-pressed={isCoreSelected}
              className={`relative z-10 w-28 h-36 rounded-2xl border bg-gradient-to-b from-[#1A39A8]/90 via-[#0C1740]/95 to-[#060914] flex flex-col items-center justify-center gap-3 transition-all duration-200 ease-[cubic-bezier(0.34,1.56,0.64,1)] active:scale-[0.97] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#7EA6FF]/80 ${
                isCoreSelected
                  ? "-translate-y-1 scale-[1.06] border-[#9BB8FF] shadow-[0_0_72px_-4px_rgba(47,91,255,0.9),inset_0_1px_0_rgba(255,255,255,0.35)]"
                  : isCorePulsed
                    ? "-translate-y-0.5 scale-[1.03] border-[#7EA6FF]/85 shadow-[0_0_68px_-6px_rgba(47,91,255,0.85),inset_0_1px_0_rgba(255,255,255,0.28)]"
                    : "border-[#7EA6FF]/50 shadow-[0_0_60px_-8px_rgba(47,91,255,0.7),inset_0_1px_0_rgba(255,255,255,0.25)] hover:-translate-y-0.5 hover:border-[#9BB8FF]/75"
              }`}
            >
              <div className="h-11 w-11 rounded-xl border border-white/20 bg-white/[0.08] flex items-center justify-center text-[#F8FAFC]">
                <ShieldCheck className="h-5 w-5 text-[#9BB8FF]" />
              </div>
              <div className="text-center">
                <div className="text-[11px] font-medium text-[#F8FAFC]">
                  Policy Engine
                </div>
                <div className="font-mono text-[9px] text-[#9BB8FF]">
                  STRICT GUARD
                </div>
              </div>
            </button>
          </div>

          {/* Right Stream: Verified Policy Outputs */}
          <div className="lg:col-span-5 flex flex-wrap lg:justify-start justify-center gap-2.5">
            {VERIFIED_OUTPUTS.map((item) => {
              const isSelected = selectedId === item.id;
              const isPaired = pairedId === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handleToggleNode(item.id)}
                  aria-pressed={isSelected}
                  className={`rounded-lg border px-3.5 py-2 font-mono text-xs transition-all duration-200 ease-[cubic-bezier(0.34,1.56,0.64,1)] active:scale-[0.97] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#7EA6FF]/80 ${
                    isSelected
                      ? "-translate-y-1 scale-[1.06] border-[#7EA6FF]/85 bg-[#152973]/95 text-white shadow-[0_10px_28px_-6px_rgba(47,91,255,0.68),inset_0_1px_0_rgba(255,255,255,0.24)]"
                      : isPaired
                        ? "-translate-y-0.5 scale-[1.02] border-[#7EA6FF]/65 bg-[#101E56]/90 text-white shadow-[0_6px_22px_-6px_rgba(47,91,255,0.48),inset_0_1px_0_rgba(255,255,255,0.16)]"
                        : "border-[#4C78FF]/30 bg-[#0A1332]/80 text-[#F8FAFC] shadow-[inset_0_1px_0_rgba(255,255,255,0.08)] hover:-translate-y-0.5 hover:border-[#7EA6FF]/55 hover:bg-[#101B45]/90"
                  }`}
                >
                  {item.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Animated Micro Pop-Up Detail Card inside fixed-height reserved slot */}
        <div className="max-w-2xl mx-auto min-h-[124px] sm:min-h-[108px] grid items-center">
          <p
            aria-hidden={isDetailOpen}
            className={`col-start-1 row-start-1 text-center font-mono text-[11px] text-[#8B95B0]/70 transition-all duration-200 ${
              isDetailOpen
                ? "opacity-0 -translate-y-1 pointer-events-none"
                : "opacity-100 translate-y-0"
            }`}
          >
            Click any input, Policy Engine, or verified output to inspect its
            code enforcement
          </p>

          <div
            role="region"
            aria-live="polite"
            aria-hidden={!isDetailOpen}
            className={`col-start-1 row-start-1 rounded-xl border border-white/[0.10] bg-[#080C1B]/90 px-5 py-4 shadow-[0_20px_50px_-18px_rgba(3,4,10,0.9),0_0_40px_-18px_rgba(47,91,255,0.35),inset_0_1px_0_rgba(255,255,255,0.08)] backdrop-blur-md transition-all duration-200 ease-[cubic-bezier(0.34,1.56,0.64,1)] ${
              isDetailOpen
                ? "opacity-100 translate-y-0 scale-100"
                : "opacity-0 translate-y-2 scale-[0.97] pointer-events-none"
            }`}
          >
            <div className="flex items-start justify-between gap-4">
              <div className="space-y-1.5 min-w-0">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="text-sm font-semibold text-[#F8FAFC]">
                    {displayedNode.label}
                  </span>
                  <span
                    className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-[10px] ${
                      displayedNode.kind === "blocked"
                        ? "border-red-500/35 bg-red-500/10 text-red-300"
                        : displayedNode.kind === "core"
                          ? "border-[#7EA6FF]/45 bg-[#1B348A]/45 text-[#9BB8FF]"
                          : "border-[#4C78FF]/40 bg-[#0F215E]/70 text-[#9BB8FF]"
                    }`}
                  >
                    {displayedNode.badgeText}
                  </span>
                  {displayedNode.pairedId && (
                    <span className="font-mono text-[10px] text-[#8B95B0]">
                      Paired: {displayedNode.pairedId}
                    </span>
                  )}
                </div>
                <p className="text-xs text-[#8B95B0] leading-relaxed">
                  {displayedNode.description}
                </p>
              </div>

              <button
                type="button"
                onClick={() => setSelectedId(null)}
                tabIndex={isDetailOpen ? 0 : -1}
                aria-label="Close guardrail detail"
                className="rounded-md border border-white/10 bg-white/[0.04] p-1 text-[#8B95B0] hover:bg-white/[0.08] hover:text-[#F8FAFC] transition-colors cursor-pointer shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#3B66FF]/70"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
