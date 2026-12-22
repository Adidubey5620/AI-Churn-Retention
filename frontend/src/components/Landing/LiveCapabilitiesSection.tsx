"use client";

import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Receipt,
  ShieldCheck,
  SlidersHorizontal,
} from "lucide-react";
import React from "react";
import { PlaygroundSection } from "@/components/Playground/PlaygroundSection";

export type CapabilityTabId = "modal" | "policy" | "telemetry" | "ledger";

export interface LiveCapabilitiesSectionProps {
  activeTab: CapabilityTabId;
  onTabChange: (tab: CapabilityTabId) => void;
}

interface CapabilityTabMeta {
  id: CapabilityTabId;
  title: string;
  description: string;
}

const CAPABILITY_TABS: readonly CapabilityTabMeta[] = [
  {
    id: "modal",
    title: "Interactive Cancel Modal",
    description:
      "Test live zero-login Gemini negotiation, Turn-1 instant greetings, and simulated Stripe v17 execution.",
  },
  {
    id: "policy",
    title: "Offer Policy Engine",
    description:
      "Configure hard caps for max discount %, pause months, Lite downsell prices, and inactivity blocks.",
  },
  {
    id: "telemetry",
    title: "Install Telemetry",
    description:
      "Monitor live Origin/HMAC diagnostic failures, verified session counts, and 1-click AI install prompts.",
  },
  {
    id: "ledger",
    title: "Commission Ledger",
    description:
      "Audit every 10% Hybrid RaaS attribution across 3 paid invoice.paid webhook cycles with $0 pause deferral.",
  },
];

function OfferPolicyPreviewCard(): React.JSX.Element {
  return (
    <div className="rounded-xl border border-white/[0.08] bg-[#070B17]/95 p-5 sm:p-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] pb-4">
        <div className="flex items-center gap-2.5">
          <SlidersHorizontal className="h-4 w-4 text-[#9BB8FF]" />
          <span className="text-sm font-medium text-[#F8FAFC]">
            TenantOfferPolicy Guardrails
          </span>
        </div>
        <span className="rounded-md border border-[#4C78FF]/35 bg-[#1B348A]/40 px-2.5 py-0.5 font-mono text-[11px] text-[#9BB8FF]">
          4 / 4 Retention Actions Validated
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {[
          {
            title: "Retention Discount Ceiling",
            value: "Max 20% off · 2 months",
            rule: "Deterministically blocked when days_inactive > 14",
          },
          {
            title: "Subscription Pause Cap",
            value: "Up to 2 months",
            rule: "Executes Stripe pause_collection (void $0 invoices)",
          },
          {
            title: "Lite Plan Downsell Target",
            value: "Starter Lite · $29.00/mo",
            rule: "Authoritative DB price_1Qx... overrides Gemini output",
          },
          {
            title: "Trial Extension Window",
            value: "7–14 days + Onboarding URL",
            rule: "Clamped strictly inside [min_days, max_days]",
          },
        ].map((item) => (
          <div
            key={item.title}
            className="rounded-xl border border-white/[0.08] bg-[#090D1C]/80 p-4 space-y-1.5"
          >
            <div className="text-xs text-[#8B95B0]">{item.title}</div>
            <div className="text-sm font-medium text-[#F8FAFC] tabular-nums">
              {item.value}
            </div>
            <div className="font-mono text-[11px] text-[#9BB8FF]">
              {item.rule}
            </div>
          </div>
        ))}
      </div>

      <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/5 px-4 py-3 flex items-center gap-2.5 text-xs text-emerald-200">
        <ShieldCheck className="h-4 w-4 text-emerald-400 shrink-0" />
        <span>
          Server-side policy router rewrites offers and subscriber copy whenever
          LLM suggestions exceed tenant bounds.
        </span>
      </div>
    </div>
  );
}

function InstallTelemetryPreviewCard(): React.JSX.Element {
  return (
    <div className="rounded-xl border border-white/[0.08] bg-[#070B17]/95 p-5 sm:p-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] pb-4">
        <div className="flex items-center gap-2.5">
          <Activity className="h-4 w-4 text-[#9BB8FF]" />
          <span className="text-sm font-medium text-[#F8FAFC]">
            Zero-Friction Install Verification &amp; Diagnostics
          </span>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-[11px] text-emerald-300">
          <CheckCircle2 className="h-3 w-3" />
          <span>Installed &amp; Verified · 18 live sessions</span>
        </span>
      </div>

      <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 space-y-2">
        <div className="flex items-center justify-between gap-2 text-xs">
          <div className="inline-flex items-center gap-2 font-medium text-amber-200">
            <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
            <span>Actionable Diagnostic Capture Example</span>
            <span className="rounded border border-amber-500/30 bg-[#03040A] px-2 py-0.5 font-mono text-[10px] text-amber-300">
              ORIGIN_NOT_ALLOWED
            </span>
          </div>
          <span className="font-mono text-[11px] text-amber-200/80">
            Auto-clears on valid /start
          </span>
        </div>
        <p className="text-xs text-zinc-200">
          Origin &apos;https://staging.acme.io&apos; is not allowed for this API
          key. Add it in Allowed Origins and click Save Origin Settings.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="rounded-xl border border-white/[0.08] bg-[#090D1C]/80 p-4 space-y-2">
          <div className="inline-flex items-center gap-2 text-xs font-medium text-[#F8FAFC]">
            <Bot className="h-3.5 w-3.5 text-[#9BB8FF]" />
            <span>1-Click AI Agent Install Prompt</span>
          </div>
          <p className="text-xs text-[#8B95B0] leading-relaxed">
            Pre-filled prompt for Cursor, Claude Code, and Copilot with your
            origin allowlist, React useEffect lifecycle, and server-only
            CHURN_RESCUE_SIGNING_SECRET rules.
          </p>
        </div>

        <div className="rounded-xl border border-white/[0.08] bg-[#090D1C]/80 p-4 space-y-2">
          <div className="text-xs font-medium text-[#F8FAFC]">
            Policy-Grounded Modal Sandbox
          </div>
          <p className="text-xs text-[#8B95B0] leading-relaxed">
            Simulate Active, Inactive (&gt;14d), and Trialing subscribers inside
            /dashboard/install against your saved policy with zero Stripe calls
            or KPI pollution.
          </p>
        </div>
      </div>
    </div>
  );
}

function CommissionLedgerPreviewCard(): React.JSX.Element {
  return (
    <div className="rounded-xl border border-white/[0.08] bg-[#070B17]/95 overflow-hidden">
      <div className="px-5 py-4 border-b border-white/[0.07] flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Receipt className="h-4 w-4 text-[#9BB8FF]" />
          <span className="text-sm font-medium text-[#F8FAFC]">
            Verified Revenue &amp; 3-Cycle Commission Ledger
          </span>
        </div>
        <span className="font-mono text-[11px] text-[#9BB8FF] tabular-nums">
          Hybrid RaaS · $29/mo + 10% verified saves
        </span>
      </div>

      <div className="grid grid-cols-3 gap-px bg-white/[0.07] border-b border-white/[0.07]">
        {[
          { label: "Verified Saved Revenue", value: "$1,341.00" },
          { label: "10% Commission Accrued", value: "$134.10" },
          { label: "$0 Pause Invoices Billed", value: "$0.00" },
        ].map((stat) => (
          <div key={stat.label} className="bg-[#090D1C] p-4 space-y-1">
            <div className="text-[11px] text-[#8B95B0]">{stat.label}</div>
            <div className="text-base font-medium text-[#F8FAFC] tabular-nums">
              {stat.value}
            </div>
          </div>
        ))}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse text-xs">
          <thead>
            <tr className="border-b border-white/[0.07] bg-[#050814] font-mono text-[10px] uppercase tracking-wider text-[#8B95B0]">
              <th className="py-2.5 px-5">Customer</th>
              <th className="py-2.5 px-4">Saved Outcome</th>
              <th className="py-2.5 px-4">Cycle</th>
              <th className="py-2.5 px-4 text-right">Paid Invoice</th>
              <th className="py-2.5 px-5 text-right">Commission</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/[0.06] font-mono text-[11px] tabular-nums">
            <tr>
              <td className="py-3 px-5 text-[#F8FAFC]">cus_Lk2a...90n</td>
              <td className="py-3 px-4 text-emerald-300">Discounted (20%)</td>
              <td className="py-3 px-4 text-[#8B95B0]">Cycle 1/3</td>
              <td className="py-3 px-4 text-right text-[#F8FAFC]">$199.20</td>
              <td className="py-3 px-5 text-right text-emerald-300">$19.92</td>
            </tr>
            <tr>
              <td className="py-3 px-5 text-[#F8FAFC]">cus_Rn9v...18c</td>
              <td className="py-3 px-4 text-[#9BB8FF]">Lite Downsell</td>
              <td className="py-3 px-4 text-[#8B95B0]">Cycle 2/3</td>
              <td className="py-3 px-4 text-right text-[#F8FAFC]">$29.00</td>
              <td className="py-3 px-5 text-right text-emerald-300">$2.90</td>
            </tr>
            <tr>
              <td className="py-3 px-5 text-[#F8FAFC]">cus_Qx8m...41p</td>
              <td className="py-3 px-4 text-zinc-300">Paused ($0 cycle)</td>
              <td className="py-3 px-4 text-[#8B95B0]">Deferred</td>
              <td className="py-3 px-4 text-right text-[#8B95B0]">$0.00</td>
              <td className="py-3 px-5 text-right text-[#8B95B0]">$0.00</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function LiveCapabilitiesSection({
  activeTab,
  onTabChange,
}: LiveCapabilitiesSectionProps): React.JSX.Element {
  return (
    <section id="live-preview" className="relative py-24 sm:py-32 scroll-mt-16">
      <div className="max-w-6xl mx-auto px-6 space-y-12">
        {/* Centered Header */}
        <div className="max-w-3xl mx-auto text-center space-y-4">
          <div className="inline-flex items-center rounded-full bg-[#1B348A]/45 border border-[#4C78FF]/35 px-3.5 py-1 text-[11px] font-medium tracking-wider uppercase text-[#9BB8FF]">
            Unified Control
          </div>
          <h2 className="text-3xl sm:text-5xl font-normal tracking-[-0.03em] leading-[1.08] text-[#F8FAFC]">
            Inspect Policies, Live Rescues,
            <br />
            Diagnostics, and Ledgers in One View.
          </h2>
        </div>

        {/* 4-Column Interactive Tab Strip */}
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {CAPABILITY_TABS.map((tab) => {
              const isActive = tab.id === activeTab;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => onTabChange(tab.id)}
                  className={`text-left rounded-xl p-4 transition-all cursor-pointer ${
                    isActive
                      ? "border-t-2 border-t-[#3B66FF] border-x border-b border-white/[0.1] bg-gradient-to-b from-[#17328F]/40 to-[#060914]/90 shadow-[inset_0_1px_0_rgba(126,166,255,0.25)]"
                      : "border border-white/[0.06] bg-[#060914]/50 hover:bg-[#090D1C]/70 hover:border-white/[0.1]"
                  }`}
                >
                  <div
                    className={`text-xs font-medium ${
                      isActive ? "text-[#F8FAFC]" : "text-[#8B95B0]"
                    }`}
                  >
                    {tab.title}
                  </div>
                  <p className="mt-1.5 text-[11px] text-[#8B95B0] leading-relaxed">
                    {tab.description}
                  </p>
                </button>
              );
            })}
          </div>

          {/* Wide Backlit Showcase Stage */}
          <div className="relative">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -inset-x-6 -bottom-8 top-12 rounded-[32px] bg-[radial-gradient(ellipse_80%_60%_at_50%_100%,rgba(47,91,255,0.45),rgba(29,58,230,0.18)_55%,transparent_80%)] blur-2xl"
            />
            <div className="relative rounded-2xl border border-white/[0.09] bg-[#060914]/95 p-3 sm:p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]">
              {activeTab === "modal" && (
                <PlaygroundSection className="border-white/[0.08] bg-[#070B17]/95 shadow-none" />
              )}
              {activeTab === "policy" && <OfferPolicyPreviewCard />}
              {activeTab === "telemetry" && <InstallTelemetryPreviewCard />}
              {activeTab === "ledger" && <CommissionLedgerPreviewCard />}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
