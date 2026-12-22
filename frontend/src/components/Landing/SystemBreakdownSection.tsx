"use client";

import { Bot, CreditCard, Lock, ShieldCheck } from "lucide-react";
import React, { useState } from "react";
import { LandingBrandMark } from "./LandingNavbar";

type BreakdownTabId = "hmac" | "gemini" | "stripe";

interface BreakdownTab {
  id: BreakdownTabId;
  title: string;
  description: string;
  highlightedNodes: readonly string[];
}

interface OrbitalNode {
  id: string;
  label: string;
  sublabel: string;
  positionClass: string;
  icon: React.ComponentType<{ className?: string }>;
}

const BREAKDOWN_TABS: readonly BreakdownTab[] = [
  {
    id: "hmac",
    title: "HMAC-Signed Embed Auth",
    description:
      "A 1.7 KB isolated iframe verifies tenant Origin headers and short-lived SHA-256 customer signatures before opening a session, preventing cus_... spoofing.",
    highlightedNodes: ["origin", "hmac"],
  },
  {
    id: "gemini",
    title: "Policy-Bounded Gemini Agent",
    description:
      "Gemini classifies the factual exit reason while deterministic Python guardrails cap discounts, enforce >14d inactivity pause rules, and clamp trial days.",
    highlightedNodes: ["policy", "gemini"],
  },
  {
    id: "stripe",
    title: "Verified Stripe Attribution",
    description:
      "Executes Stripe Connect pauses, coupons, or Lite downsells with mandatory cancel fallback and reconciles 10% commission strictly on invoice.paid webhooks.",
    highlightedNodes: ["stripe", "invoice"],
  },
];

const ORBITAL_NODES: readonly OrbitalNode[] = [
  {
    id: "origin",
    label: "Origin Allowlist",
    sublabel: "CORS + 403 guard",
    positionClass: "top-6 left-1/2 -translate-x-1/2",
    icon: ShieldCheck,
  },
  {
    id: "hmac",
    label: "HMAC-SHA256",
    sublabel: "TTL <= 3600s",
    positionClass: "top-24 right-6 sm:right-12",
    icon: Lock,
  },
  {
    id: "policy",
    label: "TenantOfferPolicy",
    sublabel: "Server truth caps",
    positionClass: "bottom-24 right-6 sm:right-12",
    icon: ShieldCheck,
  },
  {
    id: "invoice",
    label: "invoice.paid",
    sublabel: "3-cycle ledger",
    positionClass: "bottom-6 left-1/2 -translate-x-1/2",
    icon: CreditCard,
  },
  {
    id: "stripe",
    label: "Stripe Connect",
    sublabel: "Idempotent v17",
    positionClass: "bottom-24 left-6 sm:left-12",
    icon: CreditCard,
  },
  {
    id: "gemini",
    label: "Gemini Agent",
    sublabel: "Reason schema",
    positionClass: "top-24 left-6 sm:left-12",
    icon: Bot,
  },
];

export function SystemBreakdownSection(): React.JSX.Element {
  const [activeId, setActiveId] = useState<BreakdownTabId>("gemini");

  const activeTab =
    BREAKDOWN_TABS.find((t) => t.id === activeId) ?? BREAKDOWN_TABS[1]!;

  return (
    <section id="architecture" className="relative py-24 sm:py-32 scroll-mt-16">
      <div className="max-w-6xl mx-auto px-6 space-y-14">
        {/* Centered Header */}
        <div className="max-w-2xl mx-auto text-center space-y-4">
          <div className="inline-flex items-center rounded-full bg-[#1B348A]/45 border border-[#4C78FF]/35 px-3.5 py-1 text-[11px] font-medium tracking-wider uppercase text-[#9BB8FF]">
            Architecture
          </div>
          <h2 className="text-3xl sm:text-5xl font-normal tracking-[-0.03em] leading-[1.08] text-[#F8FAFC]">
            Built Around Deterministic
            <br />
            Revenue Guardrails.
          </h2>
          <p className="text-sm sm:text-base text-[#8B95B0] leading-relaxed">
            Every cancellation flows through strict cryptographic identity,
            deterministic policy routing, and verified Stripe settlement.
          </p>
        </div>

        {/* 12-Column Interactive Split */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-stretch">
          {/* Left 5 Cols: Interactive Tabs */}
          <div className="lg:col-span-5 flex flex-col justify-center divide-y divide-white/[0.07]">
            {BREAKDOWN_TABS.map((tab) => {
              const isActive = tab.id === activeTab.id;
              return (
                <div key={tab.id} className="py-2 first:pt-0 last:pb-0">
                  <button
                    type="button"
                    onClick={() => setActiveId(tab.id)}
                    className={`w-full text-left rounded-xl p-5 transition-all cursor-pointer ${
                      isActive
                        ? "bg-gradient-to-r from-[#11246B]/75 via-[#0B153F]/45 to-transparent border border-[#3B66FF]/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]"
                        : "border border-transparent hover:bg-white/[0.02]"
                    }`}
                  >
                    <div
                      className={`text-base font-medium tracking-tight ${
                        isActive ? "text-[#F8FAFC]" : "text-[#8B95B0]"
                      }`}
                    >
                      {tab.title}
                    </div>
                    {isActive && (
                      <p className="mt-2.5 text-xs sm:text-sm text-[#8B95B0] leading-relaxed">
                        {tab.description}
                      </p>
                    )}
                  </button>
                </div>
              );
            })}
          </div>

          {/* Right 7 Cols: Backlit Orbital Node Stage */}
          <div className="lg:col-span-7 relative rounded-2xl border border-white/[0.08] bg-[#060914] min-h-[380px] sm:min-h-[420px] overflow-hidden shadow-[inset_0_1px_0_rgba(255,255,255,0.08)] flex items-center justify-center">
            {/* Vivid Lower-Edge Cobalt Glow */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-x-0 bottom-0 h-56 bg-[radial-gradient(ellipse_85%_75%_at_50%_100%,rgba(47,91,255,0.52),rgba(29,58,230,0.18)_55%,transparent_80%)]"
            />

            {/* Concentric Orbital SVG Rings */}
            <svg
              aria-hidden="true"
              viewBox="0 0 420 420"
              className="pointer-events-none absolute w-[360px] h-[360px] sm:w-[410px] sm:h-[410px] text-white/[0.08]"
            >
              <circle
                cx="210"
                cy="210"
                r="92"
                fill="none"
                stroke="currentColor"
                strokeWidth="1"
              />
              <circle
                cx="210"
                cy="210"
                r="146"
                fill="none"
                stroke="currentColor"
                strokeDasharray="4 6"
                strokeWidth="1"
              />
              <circle
                cx="210"
                cy="210"
                r="196"
                fill="none"
                stroke="currentColor"
                strokeWidth="1"
              />
            </svg>

            {/* Center Glowing Churn-Rescue Emblem */}
            <div className="relative z-10 flex flex-col items-center gap-2">
              <div className="h-16 w-16 rounded-2xl border border-[#4C78FF]/45 bg-[#0B1435]/90 flex items-center justify-center shadow-[0_0_50px_-6px_rgba(47,91,255,0.7),inset_0_1px_0_rgba(255,255,255,0.15)]">
                <LandingBrandMark />
              </div>
              <span className="font-mono text-[10px] uppercase tracking-wider text-[#9BB8FF]">
                {activeTab.title}
              </span>
            </div>

            {/* Orbiting System Nodes */}
            {ORBITAL_NODES.map((node) => {
              const Icon = node.icon;
              const isHighlighted = activeTab.highlightedNodes.includes(
                node.id
              );
              return (
                <div
                  key={node.id}
                  className={`absolute z-10 ${node.positionClass} transition-all duration-300`}
                >
                  <div
                    className={`rounded-xl border px-3 py-2 flex items-center gap-2 backdrop-blur-md transition-all ${
                      isHighlighted
                        ? "border-[#4C78FF]/60 bg-[#10205C]/85 shadow-[0_0_28px_-4px_rgba(47,91,255,0.65)]"
                        : "border-white/[0.08] bg-[#090D1C]/75 opacity-60"
                    }`}
                  >
                    <Icon
                      className={`h-3.5 w-3.5 shrink-0 ${
                        isHighlighted ? "text-[#9BB8FF]" : "text-[#8B95B0]"
                      }`}
                    />
                    <div className="min-w-0">
                      <div className="text-[11px] font-medium text-[#F8FAFC] whitespace-nowrap">
                        {node.label}
                      </div>
                      <div className="font-mono text-[9px] text-[#8B95B0] whitespace-nowrap hidden sm:block">
                        {node.sublabel}
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
