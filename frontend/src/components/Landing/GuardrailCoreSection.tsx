import { ShieldCheck } from "lucide-react";
import React from "react";

const RISKY_INPUTS: readonly string[] = [
  "Prompt Injection",
  "Spoofed Customer ID",
  "Uncapped Discount",
  "Unverified Save",
  "Invalid Origin",
  "Expired Token",
];

const VERIFIED_OUTPUTS: readonly string[] = [
  "HMAC Verified",
  "Max 20% Cap",
  "2-Month Pause",
  "Lite Downsell",
  "Stripe Executed",
  "Ledger Logged",
];

export function GuardrailCoreSection(): React.JSX.Element {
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

      <div className="relative max-w-6xl mx-auto px-6 space-y-16">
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
            {RISKY_INPUTS.map((item) => (
              <span
                key={item}
                className="rounded-lg border border-red-500/20 bg-[#180B12]/80 px-3.5 py-2 font-mono text-xs text-red-200/75 shadow-[inset_0_1px_0_rgba(255,255,255,0.03)]"
              >
                {item}
              </span>
            ))}
          </div>

          {/* Centerpiece Glowing Cobalt Policy Core */}
          <div className="lg:col-span-2 flex items-center justify-center relative py-6">
            {/* Horizontal Connector Hairline Behind Core */}
            <div
              aria-hidden="true"
              className="hidden lg:block pointer-events-none absolute inset-x-[-40px] top-1/2 -translate-y-1/2 h-px bg-gradient-to-r from-red-500/25 via-[#4C78FF]/70 to-[#4C78FF]/30"
            />
            {/* Core Cobalt Backlight */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute h-40 w-40 rounded-full bg-[radial-gradient(circle,rgba(47,91,255,0.6),rgba(29,58,230,0.2)_55%,transparent_75%)] blur-xl"
            />

            <div className="relative z-10 w-28 h-36 rounded-2xl border border-[#7EA6FF]/50 bg-gradient-to-b from-[#1A39A8]/90 via-[#0C1740]/95 to-[#060914] flex flex-col items-center justify-center gap-3 shadow-[0_0_60px_-8px_rgba(47,91,255,0.7),inset_0_1px_0_rgba(255,255,255,0.25)]">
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
            </div>
          </div>

          {/* Right Stream: Verified Policy Outputs */}
          <div className="lg:col-span-5 flex flex-wrap lg:justify-start justify-center gap-2.5">
            {VERIFIED_OUTPUTS.map((item) => (
              <span
                key={item}
                className="rounded-lg border border-[#4C78FF]/30 bg-[#0A1332]/80 px-3.5 py-2 font-mono text-xs text-[#F8FAFC] shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]"
              >
                {item}
              </span>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
