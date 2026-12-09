import Link from "next/link";

export default function HomePage() {
  return (
    <main className="flex flex-1 min-h-screen flex-col items-center justify-center bg-[#0a0a0a] px-6 text-zinc-100">
      <div className="w-full max-w-md rounded-xl border border-zinc-800 bg-zinc-900/60 p-6 space-y-4">
        <h1 className="text-lg font-semibold tracking-tight">Churn-Rescue</h1>
        <p className="text-xs text-zinc-400 leading-relaxed">
          Embeddable retention modal service is running. Use the iframe route at{" "}
          <code className="rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-200">
            /embed
          </code>{" "}
          or open the simulated SaaS billing page to test end-to-end.
        </p>
        <div className="flex flex-wrap gap-2 pt-1">
          <Link
            href="/test-host.html"
            className="inline-flex h-8 items-center rounded-md bg-zinc-100 px-3 text-xs font-medium text-zinc-950 hover:bg-white"
          >
            Open Simulated Host Page
          </Link>
        </div>
      </div>
    </main>
  );
}
