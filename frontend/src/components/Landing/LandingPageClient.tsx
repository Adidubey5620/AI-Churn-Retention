"use client";

import React, { useCallback, useState } from "react";
import { GuardrailCoreSection } from "./GuardrailCoreSection";
import {
  type CapabilityTabId,
  LiveCapabilitiesSection,
} from "./LiveCapabilitiesSection";
import { LandingFooterCta } from "./LandingFooterCta";
import { LandingHero } from "./LandingHero";
import { LandingNavbar } from "./LandingNavbar";
import { StackStrip } from "./StackStrip";
import { SystemBreakdownSection } from "./SystemBreakdownSection";
import { WorkflowPracticeSection } from "./WorkflowPracticeSection";

export function LandingPageClient(): React.JSX.Element {
  const [activeCapabilityTab, setActiveCapabilityTab] =
    useState<CapabilityTabId>("modal");

  const handleLaunchDemo = useCallback(() => {
    setActiveCapabilityTab("modal");
    const target = document.getElementById("live-preview");
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, []);

  return (
    <div className="min-h-screen bg-[#03040A] text-[#F8FAFC] antialiased flex flex-col selection:bg-[#2F5BFF]/40 selection:text-white">
      <LandingNavbar onLaunchDemo={handleLaunchDemo} />

      <main className="flex-1">
        <LandingHero onLaunchDemo={handleLaunchDemo} />
        <StackStrip />
        <SystemBreakdownSection />
        <GuardrailCoreSection />
        <LiveCapabilitiesSection
          activeTab={activeCapabilityTab}
          onTabChange={setActiveCapabilityTab}
        />
        <WorkflowPracticeSection />
      </main>

      <LandingFooterCta onLaunchDemo={handleLaunchDemo} />
    </div>
  );
}
