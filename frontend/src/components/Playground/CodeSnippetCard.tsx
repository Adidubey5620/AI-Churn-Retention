"use client";

import React, { useCallback, useState } from "react";
import { Check, Copy } from "lucide-react";

const EMBED_SNIPPET = `<script src="https://cdn.churnrescue.com/v1/churn-rescue.min.js" data-api-key="cr_live_..." data-cancel-selector="#cancel-btn"></script>
<script>
  window.ChurnRescue.init({ stripeCustomerId: "cus_DemoPlayground01", subscriptionTier: "Team Plan", monthlySpendUsd: 149 });
</script>`;

export interface CodeSnippetCardProps {
  className?: string;
}

export function CodeSnippetCard({ className }: CodeSnippetCardProps) {
  const [copied, setCopied] = useState<boolean>(false);

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(EMBED_SNIPPET);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable in non-secure context
    }
  }, []);

  return (
    <div
      className={
        className
          ? `bg-[#0c0c0e] text-zinc-100 border border-zinc-800/90 rounded-xl shadow-[0_8px_24px_rgba(9,9,11,0.08)] overflow-hidden ${className}`
          : "bg-[#0c0c0e] text-zinc-100 border border-zinc-800/90 rounded-xl shadow-[0_8px_24px_rgba(9,9,11,0.08)] overflow-hidden"
      }
    >
      <div className="border-b border-zinc-800/80 px-4 py-2.5 flex items-center justify-between">
        <span className="font-mono text-xs text-zinc-300">index.html</span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-900 px-2.5 py-1 font-mono text-[11px] text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 transition-colors cursor-pointer"
        >
          {copied ? (
            <>
              <Check className="h-3.5 w-3.5 text-emerald-400" />
              <span>Copied</span>
            </>
          ) : (
            <>
              <Copy className="h-3.5 w-3.5" />
              <span>Copy</span>
            </>
          )}
        </button>
      </div>
      <pre className="overflow-x-auto p-5 font-mono text-xs leading-relaxed text-zinc-200">
        <code>{EMBED_SNIPPET}</code>
      </pre>
    </div>
  );
}
