"use client";

import { ArrowRight, Play, ShieldCheck } from "lucide-react";
import Link from "next/link";
import React from "react";
import { LandingBrandMark } from "./LandingNavbar";

export interface LandingFooterCtaProps {
  onLaunchDemo: () => void;
}

export function LandingFooterCta({
  onLaunchDemo,
}: LandingFooterCtaProps): React.JSX.Element {
  return (
    <div className="relative pt-12">
      {/* Split Cobalt-Glow CTA Banner */}
      <section className="max-w-6xl mx-auto px-6 pb-24">
        <div className="relative rounded-2xl border border-white/[0.09] bg-[#060914] overflow-hidden shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]">
          {/* Bottom-Left Electric Cobalt Radiance */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_15%_100%,rgba(47,91,255,0.52),rgba(29,58,230,0.18)_42%,transparent_66%)]"
          />

          <div className="relative grid grid-cols-1 lg:grid-cols-12 gap-8 items-center p-7 sm:p-10">
            {/* Left Copy & CTAs */}
            <div className="lg:col-span-6 space-y-5">
              <h2 className="text-3xl sm:text-4xl font-normal tracking-[-0.03em] leading-[1.1] text-[#F8FAFC]">
                Deploy Deterministic AI
                <br />
                Retention in 5 Minutes.
              </h2>
              <p className="text-sm text-[#8B95B0] max-w-md leading-relaxed">
                Connect Stripe in 30 seconds, lock your concession caps, and
                ship the 1.7 KB embed script with HMAC customer verification.
              </p>
              <div className="flex flex-wrap items-center gap-3 pt-1">
                <Link
                  href="/signup"
                  className="inline-flex h-10 items-center gap-2 rounded-lg bg-white px-4.5 text-xs font-medium text-[#03040A] hover:bg-zinc-200 transition-colors"
                >
                  <span>Open Portal</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
                <button
                  type="button"
                  onClick={onLaunchDemo}
                  className="inline-flex h-10 items-center gap-2 rounded-lg bg-white/[0.06] border border-white/15 px-4.5 text-xs font-medium text-[#F8FAFC] hover:bg-white/[0.11] transition-colors cursor-pointer"
                >
                  <Play className="h-3 w-3 fill-current" />
                  <span>Try Live Demo</span>
                </button>
              </div>
            </div>

            {/* Right Recessed Cropped Dashboard Preview */}
            <div className="lg:col-span-6">
              <div className="rounded-xl border border-white/[0.1] bg-[#080C1B]/90 p-4 sm:p-5 space-y-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]">
                <div className="flex items-center justify-between border-b border-white/[0.07] pb-2.5">
                  <span className="font-mono text-[11px] text-[#F8FAFC]">
                    /dashboard · Founder Overview
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                    <ShieldCheck className="h-3 w-3" />
                    Live &amp; Ready
                  </span>
                </div>
                <div className="grid grid-cols-3 gap-2.5">
                  {[
                    { k: "Saved MRR", v: "$18,420" },
                    { k: "Save Rate", v: "38.4%" },
                    { k: "10% RaaS Fee", v: "$1,842" },
                  ].map((cell) => (
                    <div
                      key={cell.k}
                      className="rounded-lg border border-white/[0.07] bg-[#050814] p-3 space-y-1"
                    >
                      <div className="text-[10px] text-[#8B95B0]">{cell.k}</div>
                      <div className="text-sm font-medium text-[#F8FAFC] tabular-nums">
                        {cell.v}
                      </div>
                    </div>
                  ))}
                </div>
                <div className="rounded-lg border border-[#4C78FF]/25 bg-[#0D1635]/60 px-3 py-2 flex items-center justify-between font-mono text-[10px] text-[#9BB8FF]">
                  <span>HMAC Customer Verification</span>
                  <span>Active · TTL 900s</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Multi-Column Footer + Horizon-Lit Bottom Wordmark */}
      <footer className="relative border-t border-white/[0.07] pt-14 overflow-hidden">
        <div className="relative z-10 max-w-6xl mx-auto px-6 pb-16 grid grid-cols-1 md:grid-cols-12 gap-10">
          {/* Left Brand Column */}
          <div className="md:col-span-5 space-y-4">
            <Link
              href="/"
              className="inline-flex items-center gap-2.5 text-sm font-medium text-[#F8FAFC]"
            >
              <LandingBrandMark />
              <span>Churn-Rescue</span>
            </Link>
            <p className="text-xs text-[#8B95B0] max-w-xs leading-relaxed">
              Telemetry-aware cancellation interception and deterministic
              Stripe Connect revenue recovery for B2B SaaS.
            </p>
            <div>
              <Link
                href="/test-host.html"
                className="inline-flex items-center gap-2 rounded-full border border-white/[0.1] bg-white/[0.03] px-3 py-1 font-mono text-[10px] text-[#9BB8FF] hover:bg-white/[0.07] transition-colors"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                <span>Live Iframe Harness · 1.7 KB Embed</span>
              </Link>
            </div>
          </div>

          {/* Right 3 Columns */}
          <div className="md:col-span-7 grid grid-cols-3 gap-6 text-xs">
            <div className="space-y-3">
              <div className="font-mono text-[10px] uppercase tracking-wider text-[#8B95B0]/70">
                Product
              </div>
              <ul className="space-y-2 text-[#8B95B0]">
                <li>
                  <a
                    href="#architecture"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Architecture
                  </a>
                </li>
                <li>
                  <a
                    href="#guardrails"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Guardrails
                  </a>
                </li>
                <li>
                  <a
                    href="#live-preview"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Live Preview
                  </a>
                </li>
                <li>
                  <a
                    href="#workflow"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Workflow
                  </a>
                </li>
              </ul>
            </div>

            <div className="space-y-3">
              <div className="font-mono text-[10px] uppercase tracking-wider text-[#8B95B0]/70">
                Engineering
              </div>
              <ul className="space-y-2 text-[#8B95B0]">
                <li>
                  <Link
                    href="/dashboard/policies"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Offer Policies
                  </Link>
                </li>
                <li>
                  <Link
                    href="/dashboard/install"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Install &amp; HMAC
                  </Link>
                </li>
                <li>
                  <Link
                    href="/dashboard/billing"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Connect &amp; Ledger
                  </Link>
                </li>
                <li>
                  <Link
                    href="/test-host.html"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Embed Harness
                  </Link>
                </li>
              </ul>
            </div>

            <div className="space-y-3">
              <div className="font-mono text-[10px] uppercase tracking-wider text-[#8B95B0]/70">
                Access
              </div>
              <ul className="space-y-2 text-[#8B95B0]">
                <li>
                  <Link
                    href="/login"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Sign in
                  </Link>
                </li>
                <li>
                  <Link
                    href="/signup"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Create Account
                  </Link>
                </li>
                <li>
                  <Link
                    href="/dashboard"
                    className="hover:text-[#F8FAFC] transition-colors"
                  >
                    Founder Portal
                  </Link>
                </li>
              </ul>
            </div>
          </div>
        </div>

        {/* Signature Oversized Cobalt Horizon-Lit Wordmark */}
        <div className="relative pt-6 select-none pointer-events-none">
          <div
            aria-hidden="true"
            className="absolute inset-x-0 bottom-0 h-44 bg-[radial-gradient(ellipse_75%_90%_at_50%_100%,rgba(47,91,255,0.58),rgba(29,58,230,0.22)_48%,transparent_78%)]"
          />
          <div className="relative max-w-6xl mx-auto px-4 text-center overflow-hidden">
            <div className="text-[13vw] sm:text-[11vw] xl:text-[148px] font-semibold tracking-[-0.04em] leading-[0.82] text-transparent bg-clip-text bg-gradient-to-b from-white/[0.16] via-[#7EA6FF]/[0.24] to-[#2F5BFF]/[0.08] translate-y-2">
              CHURN-RESCUE
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
