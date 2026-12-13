import Link from "next/link";
import { CodeSnippetCard } from "@/components/Playground/CodeSnippetCard";
import { PlaygroundSection } from "@/components/Playground/PlaygroundSection";

interface ArchitecturePillar {
  title: string;
  description: string;
}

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
            className="inline-flex items-center gap-2.5 text-sm font-semibold tracking-tight text-zinc-50"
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
              href="#architecture"
              className="hover:text-zinc-50 transition-colors"
            >
              Architecture
            </a>
            <a
              href="#integrate"
              className="hover:text-zinc-50 transition-colors"
            >
              Embed
            </a>
          </nav>

          <a
            href="#integrate"
            className="inline-flex h-8 items-center rounded-md bg-zinc-50 px-3.5 text-xs font-medium text-zinc-950 hover:bg-zinc-200 transition-colors"
          >
            Get Embed Code
          </a>
        </div>
      </header>

      <main className="relative flex-1">
        {/* Section 1: Centered Compact Hero */}
        <section className="pt-12 pb-10">
          <div className="max-w-3xl mx-auto px-6 text-center">
            <div className="inline-flex items-center rounded-full border border-zinc-800 bg-zinc-900/70 px-3 py-1 font-mono text-[11px] text-zinc-300 mb-5">
              1.7 KB embed · Instant Turn-1 · Stripe v17 · Policy-bound
            </div>

            <h1 className="text-4xl sm:text-5xl font-semibold tracking-tight leading-[1.08] text-zinc-50">
              Protect recurring revenue at the moment of cancellation.
            </h1>

            <p className="mt-4 text-base sm:text-lg text-zinc-400 max-w-2xl mx-auto leading-relaxed">
              Replace static exit surveys with telemetry-aware natural-language
              qualification and policy-bound Stripe pauses, downsells, or trial
              extensions.
            </p>
          </div>
        </section>

        {/* Section 2: Unified Height-Matched Interactive Workbench */}
        <section id="playground" className="pb-12 scroll-mt-20">
          <div className="max-w-6xl mx-auto px-6">
            <PlaygroundSection />
          </div>
        </section>

        {/* Section 3: 3-Column Dark Bento Architecture */}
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

        {/* Section 4: 3-Line Integration Card */}
        <section id="integrate" className="pt-4 pb-16 scroll-mt-20">
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-3 font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              3-Line Embed
            </div>
            <CodeSnippetCard />
          </div>
        </section>
      </main>

      {/* Minimal Footer */}
      <footer className="relative border-t border-zinc-800/60 py-8">
        <div className="max-w-6xl mx-auto px-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 text-xs text-zinc-500">
          <p>
            Churn-Rescue — Policy-bound cancellation interception for Stripe
            subscriptions.
          </p>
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
