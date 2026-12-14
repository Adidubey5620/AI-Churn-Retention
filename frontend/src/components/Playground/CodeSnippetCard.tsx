"use client";

import React, { useCallback, useState } from "react";
import { Check, Copy } from "lucide-react";

const EMBED_SNIPPET = `<!-- Backend: sig = HMAC-SHA256(cr_sig_..., \`\${customerId}:\${expiresAt}\`) -->
<script src="https://cdn.churnrescue.com/v1/churn-rescue.min.js"></script>
<script>
  window.ChurnRescue.init({
    apiKey: "cr_live_...",
    cancelSelector: "#cancel-btn",
    customerId: "cus_...",
    customerSignature: "<hmac_sha256>",
    signatureExpiresAt: 1767225600,
    tier: "Team Plan",
    lastActive: "2026-12-01",
    monthlySpendUsd: 149
  });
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
          ? `bg-[#0c0c0e] text-zinc-100 border border-zinc-800/80 rounded-2xl shadow-[0_20px_60px_-24px_rgba(0,0,0,0.75)] overflow-hidden ${className}`
          : "bg-[#0c0c0e] text-zinc-100 border border-zinc-800/80 rounded-2xl shadow-[0_20px_60px_-24px_rgba(0,0,0,0.75)] overflow-hidden"
      }
    >
      <div className="border-b border-zinc-800/80 bg-zinc-950/70 px-4 py-2.5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <span className="font-mono text-xs text-zinc-300">index.html</span>
          <span className="hidden sm:inline font-mono text-[11px] text-zinc-500 truncate">
            HMAC-SHA256 verified per customer
          </span>
        </div>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-900 px-2.5 py-1 font-mono text-[11px] text-zinc-300 hover:bg-zinc-800 hover:text-zinc-50 transition-colors cursor-pointer shrink-0"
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
      <pre className="overflow-x-auto p-5 font-mono text-xs leading-relaxed text-zinc-300">
        <code>{EMBED_SNIPPET}</code>
      </pre>
      <div className="border-t border-zinc-800/80 bg-zinc-950/50 px-5 py-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 text-xs text-zinc-400">
        <p>
          Both your one-time{" "}
          <code className="font-mono text-[11px] text-zinc-200">
            cr_live_...
          </code>{" "}
          API key and{" "}
          <code className="font-mono text-[11px] text-zinc-200">
            cr_sig_...
          </code>{" "}
          signing secret are issued inside{" "}
          <code className="font-mono text-[11px] text-zinc-200">
            /dashboard/install
          </code>{" "}
          after signup.
        </p>
      </div>
    </div>
  );
}
