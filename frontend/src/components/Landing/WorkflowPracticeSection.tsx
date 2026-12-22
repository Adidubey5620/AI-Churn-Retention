import {
  ArrowRight,
  CheckCircle2,
  ShieldAlert,
  Sliders,
} from "lucide-react";
import Link from "next/link";
import React from "react";

interface WorkflowPracticeCard {
  step: string;
  title: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
}

const WORKFLOW_CARDS: readonly WorkflowPracticeCard[] = [
  {
    step: "01",
    title: "Cancel Click Intercepted & Verified",
    description:
      "churn-rescue.min.js mounts an isolated iframe and verifies Origin, tenant key, and HMAC-SHA256 TTL before opening the session.",
    icon: ShieldAlert,
  },
  {
    step: "02",
    title: "Policy-Bounded Offer Negotiated",
    description:
      "Gemini diagnoses the exit reason and routes strictly through TenantOfferPolicy caps with deterministic fallback if the LLM is unavailable.",
    icon: Sliders,
  },
  {
    step: "03",
    title: "Stripe Mutated & Renewal Verified",
    description:
      "FastAPI applies the pause, coupon, or downsell via Stripe Connect and records commission only when invoice.paid clears.",
    icon: CheckCircle2,
  },
];

export function WorkflowPracticeSection(): React.JSX.Element {
  return (
    <section id="workflow" className="relative py-24 sm:py-32 scroll-mt-16">
      <div className="max-w-6xl mx-auto px-6">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-12 items-start">
          {/* Left Sticky Column */}
          <div className="lg:col-span-5 lg:sticky lg:top-24 space-y-5">
            <div className="inline-flex items-center rounded-full bg-[#1B348A]/45 border border-[#4C78FF]/35 px-3.5 py-1 text-[11px] font-medium tracking-wider uppercase text-[#9BB8FF]">
              End-to-End Flow
            </div>
            <h2 className="text-3xl sm:text-5xl font-normal tracking-[-0.03em] leading-[1.08] text-[#F8FAFC]">
              See How a Live Rescue
              <br />
              Runs in Practice.
            </h2>
            <p className="text-sm sm:text-base text-[#8B95B0] leading-relaxed">
              From the moment a subscriber clicks Cancel to verified Stripe
              renewal settlement, every step is deterministic, observable, and
              protected by mandatory cancel fallback.
            </p>
            <div className="pt-1">
              <Link
                href="/dashboard"
                className="inline-flex h-10 items-center gap-2 rounded-lg bg-white/[0.04] border border-white/10 px-4 text-xs font-medium text-[#F8FAFC] hover:bg-white/[0.08] hover:border-white/20 transition-colors"
              >
                <span>View Dashboard</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>

          {/* Right Vertically Stacked Diagonal Cobalt-Sheen Cards */}
          <div className="lg:col-span-7 space-y-5">
            {WORKFLOW_CARDS.map((card) => {
              const Icon = card.icon;
              return (
                <div
                  key={card.step}
                  className="rounded-2xl border border-white/[0.09] bg-gradient-to-br from-[#18359E]/45 via-[#090F26]/90 to-[#060914] p-6 sm:p-8 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)] space-y-4"
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="h-10 w-10 rounded-xl border border-[#4C78FF]/35 bg-[#10205C]/70 flex items-center justify-center text-[#9BB8FF]">
                      <Icon className="h-4.5 w-4.5" />
                    </div>
                    <span className="font-mono text-[11px] text-[#9BB8FF]/80">
                      STEP {card.step}
                    </span>
                  </div>

                  <div className="space-y-2">
                    <h3 className="text-lg font-medium tracking-tight text-[#F8FAFC]">
                      {card.title}
                    </h3>
                    <p className="text-xs sm:text-sm text-[#8B95B0] leading-relaxed">
                      {card.description}
                    </p>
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
