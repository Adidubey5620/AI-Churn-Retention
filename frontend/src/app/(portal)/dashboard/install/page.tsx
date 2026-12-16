import { ArrowLeft, Code2 } from "lucide-react";
import Link from "next/link";
import React from "react";

export default function InstallAndKeysPage(): React.JSX.Element {
  return (
    <div className="rounded-2xl border border-zinc-800/80 bg-zinc-900/50 p-6 sm:p-8 space-y-4 max-w-2xl">
      <div className="inline-flex items-center gap-2 rounded-md border border-zinc-800 bg-[#09090b] px-2.5 py-1 font-mono text-[11px] text-zinc-300">
        <Code2 className="h-3.5 w-3.5" />
        <span>Step 5.11 Placeholder</span>
      </div>
      <div className="space-y-2">
        <h2 className="text-base font-semibold tracking-tight text-zinc-100">
          Install Snippet &amp; Key Rotation
        </h2>
        <p className="text-xs text-zinc-400 leading-relaxed">
          Allowed origin management, live embed script snippet, API key rotation,
          and HMAC customer signing secret controls will mount here in Step
          5.11.
        </p>
      </div>
      <div>
        <Link
          href="/dashboard"
          className="inline-flex items-center gap-1.5 h-9 rounded-md border border-zinc-800 bg-zinc-900 px-3.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 transition-colors"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          <span>Back to Overview</span>
        </Link>
      </div>
    </div>
  );
}
