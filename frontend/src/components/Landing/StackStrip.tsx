import {
  Code2,
  CreditCard,
  Database,
  Lock,
  Server,
  Sparkles,
} from "lucide-react";
import React from "react";

interface StackTile {
  label: string;
  sublabel: string;
  icon: React.ComponentType<{ className?: string }>;
}

const STACK_TILES: readonly StackTile[] = [
  { label: "Stripe Connect", sublabel: "v17 Async", icon: CreditCard },
  { label: "Gemini AI", sublabel: "Structured JSON", icon: Sparkles },
  { label: "FastAPI", sublabel: "Strict Pydantic", icon: Server },
  { label: "PostgreSQL", sublabel: "Neon + Ledger", icon: Database },
  { label: "Clerk Auth", sublabel: "RS256 BFF", icon: Lock },
  { label: "1.7 KB Embed", sublabel: "HMAC Iframe", icon: Code2 },
];

export function StackStrip(): React.JSX.Element {
  return (
    <section
      aria-label="Core infrastructure stack"
      className="border-y border-white/[0.07] bg-[#050711]/70 py-7"
    >
      <div className="max-w-6xl mx-auto px-6">
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          {STACK_TILES.map((tile) => {
            const Icon = tile.icon;
            return (
              <div
                key={tile.label}
                className="rounded-xl border border-white/[0.08] bg-[#090D1C]/70 px-3.5 py-3 flex items-center gap-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]"
              >
                <div className="h-8 w-8 rounded-lg border border-white/[0.08] bg-[#050814] flex items-center justify-center text-[#9BB8FF] shrink-0">
                  <Icon className="h-4 w-4" />
                </div>
                <div className="min-w-0">
                  <div className="text-xs font-medium text-[#F8FAFC] truncate">
                    {tile.label}
                  </div>
                  <div className="font-mono text-[10px] text-[#8B95B0] truncate">
                    {tile.sublabel}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
