"use client";

import {
  Activity,
  ArrowUpRight,
  Code2,
  CreditCard,
  LayoutDashboard,
  Play,
  ShieldCheck,
  SlidersHorizontal,
} from "lucide-react";
import Link from "next/link";
import React from "react";
import { LandingBrandMark } from "./LandingNavbar";

export interface LandingHeroProps {
  onLaunchDemo: () => void;
}

interface HeroKpiCard {
  label: string;
  value: string;
  subtext: string;
}

interface HeroRecentRow {
  customer: string;
  plan: string;
  action: string;
  impact: string;
}

const HERO_KPIS: readonly HeroKpiCard[] = [
  { label: "Saved MRR", value: "$18,420", subtext: "+14.2% net retained" },
  { label: "Save Rate", value: "38.4%", subtext: "Across 142 sessions" },
  { label: "Verified Renewals", value: "49", subtext: "Cleared invoice.paid" },
  { label: "Policy Compliance", value: "100%", subtext: "0 uncapped offers" },
];

const HERO_RECENT_ROWS: readonly HeroRecentRow[] = [
  {
    customer: "cus_Qx8m...41p",
    plan: "Team · $149/mo",
    action: "2-Mo Pause",
    impact: "Inactive 21d guard",
  },
  {
    customer: "cus_Lk2a...90n",
    plan: "Growth · $249/mo",
    action: "20% Coupon (2 mo)",
    impact: "Verified renewal",
  },
  {
    customer: "cus_Rn9v...18c",
    plan: "Pro · $99/mo",
    action: "Lite Downsell ($29)",
    impact: "Zero proration",
  },
];

export function LandingHero({
  onLaunchDemo,
}: LandingHeroProps): React.JSX.Element {
  return (
    <section className="relative pt-14 sm:pt-20 pb-20 sm:pb-28 overflow-hidden">
      {/* Subtle Top Atmosphere */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 -top-24 h-[420px] bg-[radial-gradient(ellipse_60%_50%_at_50%_0%,rgba(29,58,230,0.22),transparent_70%)]"
      />

      <div className="relative max-w-6xl mx-auto px-6">
        {/* Centered Header Copy */}
        <div className="max-w-3xl mx-auto text-center">
          <div className="inline-flex items-center gap-2 rounded-full bg-[#1B348A]/45 border border-[#4C78FF]/35 px-3.5 py-1 text-[11px] font-medium tracking-wider uppercase text-[#9BB8FF] mb-6">
            <span className="h-1.5 w-1.5 rounded-full bg-[#7EA6FF]" />
            <span>Deterministic AI Retention Engine</span>
          </div>

          <h1 className="text-4xl sm:text-6xl font-normal tracking-[-0.03em] leading-[1.08] text-[#F8FAFC]">
            Turn Cancel Clicks Into
            <br />
            Verified Revenue.
          </h1>

          <p className="mt-5 text-sm sm:text-base text-[#8B95B0] max-w-2xl mx-auto leading-relaxed">
            Policy-bounded Gemini negotiation inside a 1.7 KB HMAC-signed embed,
            executing real Stripe Connect pauses, downsells, and discounts
            attributed strictly on paid renewal invoices.
          </p>

          <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              onClick={onLaunchDemo}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-white px-4.5 text-xs font-medium text-[#03040A] hover:bg-zinc-200 transition-colors cursor-pointer"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              <span>Try Live Modal</span>
            </button>
            <Link
              href="/dashboard"
              className="inline-flex h-10 items-center gap-1.5 rounded-lg bg-white/[0.04] border border-white/10 px-4.5 text-xs font-medium text-zinc-200 hover:bg-white/[0.08] hover:border-white/20 transition-colors"
            >
              <span>Open Dashboard</span>
              <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>

        {/* Signature Backlit Command Center Frame */}
        <div className="relative mt-14 sm:mt-16">
          {/* Flanking Subtle Architectural Hairlines + Dots */}
          <div
            aria-hidden="true"
            className="hidden lg:flex items-center justify-between pointer-events-none absolute -inset-x-24 top-1/2 -translate-y-1/2"
          >
            <div className="w-20 flex items-center gap-2">
              <span className="h-px flex-1 bg-gradient-to-r from-transparent to-white/20" />
              <span className="h-1 w-1 rounded-full bg-[#7EA6FF]" />
            </div>
            <div className="w-20 flex items-center gap-2">
              <span className="h-1 w-1 rounded-full bg-[#7EA6FF]" />
              <span className="h-px flex-1 bg-gradient-to-l from-transparent to-white/20" />
            </div>
          </div>

          {/* Layered Electric-Cobalt Backlight Glow */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -inset-x-10 -top-8 -bottom-10 rounded-[36px] bg-[radial-gradient(ellipse_75%_65%_at_50%_45%,rgba(47,91,255,0.48),rgba(29,58,230,0.22)_50%,transparent_76%)] blur-2xl"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-12 -top-3 h-28 rounded-full bg-[radial-gradient(ellipse_at_center,rgba(126,166,255,0.34),transparent_70%)] blur-xl"
          />

          {/* Dark-Glass Command Center Window */}
          <div className="relative rounded-2xl border border-white/[0.09] bg-[#070A16]/95 shadow-[inset_0_1px_0_rgba(255,255,255,0.09),0_32px_90px_-24px_rgba(0,0,0,0.95)] overflow-hidden backdrop-blur-xl">
            {/* Window Title Bar */}
            <div className="h-11 px-4 border-b border-white/[0.07] bg-[#050711]/90 flex items-center justify-between gap-4">
              <div className="flex items-center gap-3 min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-full bg-white/15" />
                  <span className="h-2.5 w-2.5 rounded-full bg-white/15" />
                  <span className="h-2.5 w-2.5 rounded-full bg-white/15" />
                </div>
                <span className="h-3.5 w-px bg-white/10" />
                <div className="inline-flex items-center gap-2 text-xs font-medium text-[#F8FAFC] truncate">
                  <LandingBrandMark />
                  <span>Churn-Rescue Command Center</span>
                </div>
              </div>

              <div className="flex items-center gap-2.5 shrink-0">
                <span className="hidden sm:inline-flex items-center gap-1.5 rounded-md border border-[#4C78FF]/30 bg-[#1B348A]/35 px-2.5 py-1 font-mono text-[10px] text-[#9BB8FF]">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#7EA6FF]" />
                  Stripe Connect: Active
                </span>
                <button
                  type="button"
                  onClick={onLaunchDemo}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#4C78FF]/50 bg-[#2F5BFF]/20 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#2F5BFF]/35 transition-colors cursor-pointer"
                >
                  <Play className="h-3 w-3 fill-current" />
                  <span>Simulate Cancel Click</span>
                </button>
              </div>
            </div>

            {/* Inner Workspace Grid */}
            <div className="grid grid-cols-1 lg:grid-cols-12">
              {/* Mock Sidebar */}
              <div className="hidden lg:flex lg:col-span-3 border-r border-white/[0.07] bg-[#040610]/85 p-4 flex-col justify-between gap-6">
                <div className="space-y-4">
                  <div className="rounded-xl border border-white/[0.07] bg-[#090D1C]/80 p-3 space-y-1">
                    <div className="text-xs font-medium text-[#F8FAFC]">
                      Acme SaaS Workspace
                    </div>
                    <div className="font-mono text-[10px] text-[#8B95B0]">
                      cr_live_9f3a... · HMAC On
                    </div>
                  </div>

                  <div className="space-y-1 text-xs">
                    {[
                      {
                        label: "Overview",
                        icon: LayoutDashboard,
                        active: true,
                      },
                      {
                        label: "Offer Policies",
                        icon: SlidersHorizontal,
                        active: false,
                      },
                      { label: "Install & Keys", icon: Code2, active: false },
                      {
                        label: "Billing & Connect",
                        icon: CreditCard,
                        active: false,
                      },
                    ].map((nav) => {
                      const Icon = nav.icon;
                      return (
                        <div
                          key={nav.label}
                          className={`flex items-center gap-2.5 rounded-lg px-3 py-2 ${
                            nav.active
                              ? "bg-[#11246B]/60 border border-[#4C78FF]/30 text-[#F8FAFC]"
                              : "text-[#8B95B0]"
                          }`}
                        >
                          <Icon className="h-3.5 w-3.5 shrink-0" />
                          <span>{nav.label}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                <div className="rounded-xl border border-white/[0.07] bg-[#090D1C]/70 p-3 space-y-1.5 text-[11px]">
                  <div className="flex items-center justify-between text-[#8B95B0]">
                    <span>Guardrail Status</span>
                    <span className="font-mono text-[#9BB8FF]">Locked</span>
                  </div>
                  <div className="flex items-center justify-between text-[#8B95B0]">
                    <span>Max Discount</span>
                    <span className="font-mono text-[#F8FAFC] tabular-nums">
                      20% · 2 mo
                    </span>
                  </div>
                </div>
              </div>

              {/* Mock Main Content */}
              <div className="lg:col-span-9 p-5 sm:p-6 space-y-5 bg-[radial-gradient(ellipse_85%_60%_at_65%_0%,rgba(29,58,230,0.14),transparent_70%)]">
                {/* 4 Top KPIs */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  {HERO_KPIS.map((kpi) => (
                    <div
                      key={kpi.label}
                      className="rounded-xl border border-white/[0.08] bg-[#090D1C]/80 p-3.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] space-y-1"
                    >
                      <div className="text-[11px] text-[#8B95B0]">
                        {kpi.label}
                      </div>
                      <div className="text-lg sm:text-xl font-medium tracking-tight text-[#F8FAFC] tabular-nums">
                        {kpi.value}
                      </div>
                      <div className="font-mono text-[10px] text-[#9BB8FF]">
                        {kpi.subtext}
                      </div>
                    </div>
                  ))}
                </div>

                {/* Live Retention Pipeline Bar */}
                <div className="rounded-xl border border-white/[0.08] bg-[#090D1C]/75 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="inline-flex items-center gap-2 text-xs font-medium text-[#F8FAFC]">
                      <Activity className="h-3.5 w-3.5 text-[#7EA6FF]" />
                      <span>Deterministic Retention Pipeline</span>
                    </div>
                    <span className="font-mono text-[10px] text-[#8B95B0]">
                      Turn-1 Instant · Stripe v17 Async
                    </span>
                  </div>

                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {[
                      { step: "01", label: "HMAC & Origin Verify" },
                      { step: "02", label: "Reason Classified" },
                      { step: "03", label: "Policy Cap Enforced" },
                      { step: "04", label: "invoice.paid Logged" },
                    ].map((node) => (
                      <div
                        key={node.step}
                        className="rounded-lg border border-[#4C78FF]/25 bg-[#0D1635]/70 px-3 py-2 flex items-center gap-2"
                      >
                        <span className="font-mono text-[10px] text-[#7EA6FF]">
                          {node.step}
                        </span>
                        <span className="text-[11px] text-[#F8FAFC] truncate">
                          {node.label}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Recent Rescues Table Preview + Interactive CTA */}
                <div className="rounded-xl border border-white/[0.08] bg-[#090D1C]/75 overflow-hidden">
                  <div className="px-4 py-2.5 border-b border-white/[0.07] flex items-center justify-between">
                    <span className="text-xs font-medium text-[#F8FAFC]">
                      Recent Verified Saves
                    </span>
                    <span className="inline-flex items-center gap-1 font-mono text-[10px] text-emerald-300">
                      <ShieldCheck className="h-3 w-3" />
                      <span>Strict Tenant Isolation</span>
                    </span>
                  </div>
                  <div className="divide-y divide-white/[0.06] text-xs">
                    {HERO_RECENT_ROWS.map((row) => (
                      <div
                        key={row.customer}
                        className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-3"
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <span className="font-mono text-[11px] text-[#F8FAFC]">
                            {row.customer}
                          </span>
                          <span className="text-[11px] text-[#8B95B0] hidden sm:inline">
                            {row.plan}
                          </span>
                        </div>
                        <div className="flex items-center gap-2.5">
                          <span className="rounded-md border border-[#4C78FF]/30 bg-[#1B348A]/35 px-2 py-0.5 font-mono text-[10px] text-[#9BB8FF]">
                            {row.action}
                          </span>
                          <span className="font-mono text-[10px] text-[#8B95B0]">
                            {row.impact}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
