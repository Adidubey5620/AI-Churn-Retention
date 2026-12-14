import Link from "next/link";
import { ArrowRight, Check } from "lucide-react";
import { CodeSnippetCard } from "@/components/Playground/CodeSnippetCard";
import { PlaygroundSection } from "@/components/Playground/PlaygroundSection";

interface WorkflowStep {
  step: string;
  title: string;
  description: string;
}

interface ArchitecturePillar {
  title: string;
  description: string;
}

const HOW_IT_WORKS_STEPS: readonly WorkflowStep[] = [
  {
    step: "01",
    title: "Connect Stripe & Lock Policy Caps",
    description:
      "Sign up, link your Stripe account via Stripe Connect OAuth, and set strict upper bounds for pauses, Lite downgrades, trial extensions, and stepped discounts.",
  },
  {
    step: "02",
    title: "Sign & Drop In the 3-Line Embed",
    description:
      "Whitelist your app domain, sign customerId:expiresAt on your backend with your cr_sig_... secret, and mount the 1.7 KB script on your existing Cancel button.",
  },
  {
    step: "03",
    title: "Audit Every Saved Invoice",
    description:
      "Track live save rates and verified 3-cycle Stripe invoice attributions directly inside your Founder Dashboard.",
  },
];

const ARCHITECTURE_PILLARS: readonly ArchitecturePillar[] = [
  {
    title: "Deterministic Policy Routing",
    description:
      "Decouples Gemini factual churn-reason classification from per-tenant Python policy rules—enforcing offer allowlists, inactivity discount guards, and concession caps.",
  },
  {
    title: "Bounded Multi-Offer Execution",
    description:
      "Presents 1 primary offer and at most 1 alternative offer validated against server truth overrides, with mandatory cancel_at_period_end fallback on terminal Stripe errors.",
  },
  {
    title: "Verified-Save Attribution",
    description:
      "Tracks a 10% commission across 3 paid Stripe webhook cycles strictly for completed retention saves while deferring $0 pause and trial-extension invoices.",
  },
];

const BILLING_RULES: readonly string[] = [
  "$0 commission while a subscriber is paused ($0 invoice) or on a free trial extension.",
  "Attribution stops immediately if the subscriber cancels before cycle 3.",
  "Mandatory cancel fallback ensures subscribers are not trapped if a Stripe offer call fails.",
];

export default function HomePage() {
  return (
    <div className="relative min-h-screen bg-[#09090b] text-zinc-50 antialiased flex flex-col">
      {/* Subtle Top Monochrome Radial Glow */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[420px] bg-[radial-gradient(ellipse_75%_40%_at_50%_-10%,rgba(255,255,255,0.06),transparent)]"
      />

      {/* Sticky Top Navbar */}
      <header className="h-14 sticky top-0 z-40 bg-zinc-950/80 backdrop-blur-md border-b border-zinc-800/60">
        <div className="max-w-6xl mx-auto px-6 h-full flex items-center justify-between gap-4">
          <Link
            href="/"
            className="inline-flex items-center gap-2.5 text-sm font-semibold tracking-tight text-zinc-50 shrink-0"
          >
            <svg
              aria-hidden="true"
              width="18"
              height="18"
              viewBox="0 0 18 18"
              fill="none"
              className="shrink-0 text-zinc-100"
            >
              <rect
                x="1.5"
                y="1.5"
                width="15"
                height="15"
                rx="3.5"
                stroke="currentColor"
                strokeWidth="1.5"
              />
              <path
                d="M5.5 9H12.5M9 5.5V12.5"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
              />
            </svg>
            <span>Churn-Rescue</span>
          </Link>

          <nav
            aria-label="Primary navigation"
            className="hidden md:flex items-center gap-7 text-xs font-medium text-zinc-400"
          >
            <a
              href="#playground"
              className="hover:text-zinc-50 transition-colors"
            >
              Playground
            </a>
            <a
              href="#how-it-works"
              className="hover:text-zinc-50 transition-colors"
            >
              How It Works
            </a>
            <a
              href="#pricing"
              className="hover:text-zinc-50 transition-colors"
            >
              Pricing
            </a>
            <a
              href="#integrate"
              className="hover:text-zinc-50 transition-colors"
            >
              Embed
            </a>
          </nav>

          <div className="flex items-center gap-4 shrink-0">
            <Link
              href="/login"
              className="text-xs font-medium text-zinc-400 hover:text-zinc-50 transition-colors"
            >
              Log in
            </Link>
            <Link
              href="/signup"
              className="inline-flex h-8 items-center rounded-md bg-zinc-50 px-3.5 text-xs font-medium text-zinc-950 hover:bg-zinc-200 transition-colors"
            >
              Get Started
            </Link>
          </div>
        </div>
      </header>

      <main className="relative flex-1">
        {/* Section 1: Centered Compact Hero */}
        <section className="pt-10 pb-8">
          <div className="max-w-3xl mx-auto px-6 text-center">
            <div className="inline-flex items-center rounded-full border border-zinc-800 bg-zinc-900/70 px-3 py-1 font-mono text-[11px] text-zinc-300 mb-4">
              1.7 KB embed · Instant Turn-1 · Stripe Connect · HMAC-signed
            </div>

            <h1 className="text-4xl sm:text-5xl font-semibold tracking-tight leading-[1.08] text-zinc-50">
              Protect recurring revenue at the moment of cancellation.
            </h1>

            <p className="mt-4 text-base sm:text-lg text-zinc-400 max-w-2xl mx-auto leading-relaxed">
              Replace static exit surveys with telemetry-aware natural-language
              intent verification and policy-bound Stripe pauses, downsells, or
              trial extensions.
            </p>
          </div>
        </section>

        {/* Section 2: Unified Height-Matched Interactive Workbench */}
        <section id="playground" className="pb-14 scroll-mt-20">
          <div className="max-w-6xl mx-auto px-6">
            <PlaygroundSection />
          </div>
        </section>

        {/* Section 3: How It Works (3-Step Setup Flow) */}
        <section id="how-it-works" className="py-10 scroll-mt-20">
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-3 font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              How It Works
            </div>
            <div className="rounded-2xl border border-zinc-800/80 bg-zinc-900/30 grid grid-cols-1 md:grid-cols-3 divide-y md:divide-y-0 md:divide-x divide-zinc-800/80">
              {HOW_IT_WORKS_STEPS.map((item) => (
                <div key={item.step} className="p-6 space-y-2.5">
                  <div className="font-mono text-[11px] font-medium text-zinc-400">
                    {item.step}
                  </div>
                  <h2 className="text-sm font-semibold text-zinc-100">
                    {item.title}
                  </h2>
                  <p className="text-xs text-zinc-400 leading-relaxed">
                    {item.description}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Section 4: 3-Column Dark Bento Architecture */}
        <section id="architecture" className="py-10 scroll-mt-20">
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-3 font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Architecture
            </div>
            <div className="rounded-2xl border border-zinc-800/80 bg-zinc-900/30 grid grid-cols-1 md:grid-cols-3 divide-y md:divide-y-0 md:divide-x divide-zinc-800/80">
              {ARCHITECTURE_PILLARS.map((pillar) => (
                <div key={pillar.title} className="p-6 space-y-2">
                  <h2 className="text-sm font-semibold text-zinc-100">
                    {pillar.title}
                  </h2>
                  <p className="text-xs text-zinc-400 leading-relaxed">
                    {pillar.description}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Section 5: Hardened Signed-Token Embed Card */}
        <section id="integrate" className="py-10 scroll-mt-20">
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-3 font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              3-Line Signed Embed
            </div>
            <CodeSnippetCard />
          </div>
        </section>

        {/* Section 6: Transparent Pricing */}
        <section id="pricing" className="pt-10 pb-16 scroll-mt-20">
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-3 font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Pricing
            </div>
            <div className="rounded-2xl border border-zinc-800/80 bg-zinc-900/30 p-6 sm:p-8 grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
              {/* Primary Plan Summary */}
              <div className="lg:col-span-7 space-y-6">
                <div className="space-y-2">
                  <div className="inline-flex items-center rounded-md border border-zinc-800 bg-zinc-900 px-2.5 py-0.5 font-mono text-[11px] text-zinc-300">
                    Self-Serve Hybrid RaaS · Growth Plan
                  </div>
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 pt-1">
                    <span className="text-3xl font-semibold tracking-tight text-zinc-50">
                      $29
                    </span>
                    <span className="text-sm text-zinc-400">
                      / month base +
                    </span>
                    <span className="text-2xl font-semibold tracking-tight text-zinc-100">
                      10%
                    </span>
                    <span className="text-sm text-zinc-400">
                      per verified save
                    </span>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="rounded-xl border border-zinc-800/80 bg-[#0c0c0e] p-4 space-y-1.5">
                    <div className="font-mono text-[11px] uppercase tracking-wider text-zinc-500">
                      Base Platform Fee
                    </div>
                    <div className="text-sm font-semibold text-zinc-100">
                      $29 / month
                    </div>
                    <p className="text-xs text-zinc-400 leading-relaxed">
                      Unlimited cancel-flow sessions, founder portal, Stripe
                      Connect OAuth, policy guardrails, HMAC customer
                      verification, and live commission ledger.
                    </p>
                  </div>

                  <div className="rounded-xl border border-zinc-800/80 bg-[#0c0c0e] p-4 space-y-1.5">
                    <div className="font-mono text-[11px] uppercase tracking-wider text-zinc-500">
                      Verified-Save Commission
                    </div>
                    <div className="text-sm font-semibold text-zinc-100">
                      10% · Up to 3 cycles
                    </div>
                    <p className="text-xs text-zinc-400 leading-relaxed">
                      Charged strictly on actual paid post-save Stripe invoices
                      for up to 3 billing cycles per saved subscriber.
                    </p>
                  </div>
                </div>
              </div>

              {/* Billing Rules + CTA */}
              <div className="lg:col-span-5 rounded-xl border border-zinc-800/80 bg-[#0c0c0e] p-6 space-y-5">
                <div className="font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                  Billing Rules
                </div>
                <ul className="space-y-3">
                  {BILLING_RULES.map((rule) => (
                    <li
                      key={rule}
                      className="flex items-start gap-2.5 text-xs text-zinc-300 leading-relaxed"
                    >
                      <Check className="h-3.5 w-3.5 text-emerald-400 shrink-0 mt-0.5" />
                      <span>{rule}</span>
                    </li>
                  ))}
                </ul>

                <div className="pt-2 space-y-2.5">
                  <Link
                    href="/signup"
                    className="inline-flex w-full h-10 items-center justify-center gap-2 rounded-md bg-zinc-50 px-4 text-xs font-medium text-zinc-950 hover:bg-zinc-200 transition-colors"
                  >
                    <span>Create Free Account</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                  <p className="text-center text-[11px] text-zinc-500">
                    Test the playground free · Connect Stripe &amp; activate
                    billing when ready
                  </p>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* Minimal Footer */}
      <footer className="relative border-t border-zinc-800/60 py-8">
        <div className="max-w-6xl mx-auto px-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 text-xs text-zinc-500">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <span className="font-medium text-zinc-300">Churn-Rescue</span>
            <a
              href="#playground"
              className="hover:text-zinc-200 transition-colors"
            >
              Playground
            </a>
            <a href="#pricing" className="hover:text-zinc-200 transition-colors">
              Pricing
            </a>
            <Link href="/login" className="hover:text-zinc-200 transition-colors">
              Log in
            </Link>
            <Link
              href="/signup"
              className="hover:text-zinc-200 transition-colors"
            >
              Sign up
            </Link>
          </div>
          <Link
            href="/test-host.html"
            className="font-mono text-[11px] text-zinc-400 hover:text-zinc-100 transition-colors"
          >
            Open raw cross-origin iframe harness →
          </Link>
        </div>
      </footer>
    </div>
  );
}
