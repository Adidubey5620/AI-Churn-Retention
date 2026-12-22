import React, { Suspense } from "react";
import { BillingConnectWorkspace } from "@/components/Portal/BillingConnectWorkspace";

function BillingLoadingFallback(): React.JSX.Element {
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="h-56 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
        <div className="h-56 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
      </div>
      <div className="h-72 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
    </div>
  );
}

export default function BillingAndConnectPage(): React.JSX.Element {
  return (
    <Suspense fallback={<BillingLoadingFallback />}>
      <BillingConnectWorkspace />
    </Suspense>
  );
}
