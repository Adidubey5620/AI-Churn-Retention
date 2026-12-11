import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { CodeSnippetCard } from "@/components/Playground/CodeSnippetCard";
import { PlaygroundSection } from "@/components/Playground/PlaygroundSection";

const HERO_SPEC_PILLS: readonly string[] = [
  "1.7 KB gzipped embed",
  "Instant Turn-1",
  "Stripe v17",
  "Mandatory cancel fallback",
];

interface ArchitecturePillar {
  title: string;
  description: string;
}

const ARCHITECTURE_PILLARS: readonly ArchitecturePillar[] = [
  {
    title: "Deterministic Turn-1 Open",
    description:
      "Pre-warmed hidden iframe and telemetry-matched opening prompt. Modal paints immediately with zero LLM wait or token spend on abandoned opens.",
  },
  {
    title: "Policy-Bound Multi-Offer Routing",
    description:
      "Returns 1 Primary offer and at most 1 Alternative offer, constrained by PostgreSQL tenant truth overrides and anti-tampering /resolve checks.",
  },
  {
    title: "Compliance-Safe Stripe Execution",
    description:
      "Executes Stripe v17 pause collection, Lite tier plan switches, trial extensions, or coupons, with mandatory cancel_at_period_end fallback on terminal errors.",
  },
];

export default function HomePage() {
  return (
    <div className="min-h-screen bg-[#fafafa] text-zinc-950 antialiased flex flex-col">
      {/* Sticky Top Navbar */}
      <header className="h-14 sticky top-0 z-40 bg-white/85 backdrop-blur-md border-b border-zinc-200/80">
        <div className="max-w-6xl mx-auto px-6 h-full flex items-center justify-between gap-4">
          <Link
            href="/"
            className="inline-flex items-center gap-2.5 text-sm font-semibold tracking-tight text-zinc-950"
          >
            <svg
              aria-hidden="true"
              width="18"
              height="18"
              viewBox="0 0 18 18"
              fill="none"
              className="shrink-0 text-zinc-950"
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
            className="hidden md:flex items-center gap-7 text-xs font-medium text-zinc-600"
          >
            <a
              href="#playground"
              className="hover:text-zinc-950 transition-colors"
            >
              Live Playground
            </a>
            <a
              href="#architecture"
              className="hover:text-zinc-950 transition-colors"
            >
              Architecture
            </a>
            <a
              href="#integrate"
              className="hover:text-zinc-950 transition-colors"
            >
              3-Line Embed
            </a>
          </nav>

          <a
            href="#playground"
            className="inline-flex h-8 items-center rounded-md bg-zinc-950 px-3.5 text-xs font-medium text-white hover:bg-zinc-800 transition-colors"
          >
            Try Playground
          </a>
        </div>
      </header>

      <main className="flex-1">
        {/* Section 1: Compact Calm-Copy Hero */}
        <section className="pt-12 pb-10">
          <div className="max-w-6xl mx-auto px-6">
            <div className="flex flex-wrap items-center gap-2 mb-6">
              {HERO_SPEC_PILLS.map((pill) => (
                <span
                  key={pill}
                  className="inline-flex items-center rounded-full bg-white border border-zinc-200 px-2.5 py-1 font-mono text-[11px] text-zinc-600 shadow-[0_1px_2px_rgba(0,0,0,0.03)]"
                >
                  {pill}
                </span>
              ))}
            </div>

            <h1 className="text-3xl sm:text-5xl font-semibold tracking-tight leading-[1.08] max-w-3xl text-zinc-950">
              Protect recurring revenue at the moment of cancellation.
            </h1>

            <p className="mt-5 text-base sm:text-lg text-zinc-600 max-w-2xl leading-relaxed">
              Replace static exit surveys with telemetry-aware retention flows.
              Verify real subscriber intent in natural language and execute
              policy-bound Stripe pauses, downsells, or trial extensions—without
              blanket discounts or choice overload.
            </p>

            <div className="mt-7 flex flex-wrap items-center gap-3">
              <a
                href="#playground"
                className="inline-flex h-10 items-center gap-2 rounded-md bg-zinc-950 px-4 text-xs font-medium text-white hover:bg-zinc-800 transition-colors"
              >
                <span>Try Playground</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </a>
              <a
                href="#integrate"
                className="inline-flex h-10 items-center rounded-md bg-white text-zinc-900 border border-zinc-200 px-4 text-xs font-medium hover:bg-zinc-50 hover:border-zinc-300 shadow-[0_1px_2px_rgba(0,0,0,0.03)] transition-colors"
              >
                3-Line Embed
              </a>
            </div>
          </div>
        </section>

        {/* Section 2: Centerpiece 12-Column Interactive Playground */}
        <section id="playground" className="py-8 scroll-mt-16">
          <div className="max-w-6xl mx-auto px-6">
            <PlaygroundSection />
          </div>
        </section>

        {/* Section 3: 3-Column Architectural Pillars */}
        <section id="architecture" className="py-12 scroll-mt-16">
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-3 font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Architecture
            </div>
            <div className="bg-white border border-zinc-200/90 rounded-xl shadow-[0_1px_2px_rgba(0,0,0,0.04)] grid grid-cols-1 md:grid-cols-3 divide-y md:divide-y-0 md:divide-x divide-zinc-200/80">
              {ARCHITECTURE_PILLARS.map((pillar) => (
                <div key={pillar.title} className="p-6 space-y-2">
                  <h2 className="text-sm font-semibold text-zinc-950">
                    {pillar.title}
                  </h2>
                  <p className="text-xs text-zinc-600 leading-relaxed">
                    {pillar.description}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Section 4: 3-Line Integration Card */}
        <section id="integrate" className="pt-4 pb-16 scroll-mt-16">
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-3 font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              3-Line Embed
            </div>
            <CodeSnippetCard />
          </div>
        </section>
      </main>

      {/* Minimal Footer */}
      <footer className="border-t border-zinc-200/80 py-8">
        <div className="max-w-6xl mx-auto px-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 text-xs text-zinc-500">
          <p>
            Churn-Rescue — Policy-bound cancellation interception for Stripe
            subscriptions.
          </p>
          <a
            href="/test-host.html"
            className="font-mono text-[11px] text-zinc-600 hover:text-zinc-950 transition-colors"
          >
            Open raw cross-origin iframe harness →
          </a>
        </div>
      </footer>
    </div>
  );
}
