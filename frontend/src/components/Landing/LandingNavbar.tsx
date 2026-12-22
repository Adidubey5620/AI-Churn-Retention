"use client";

import Link from "next/link";
import React from "react";

export interface LandingNavbarProps {
  onLaunchDemo: () => void;
}

export function LandingBrandMark(): React.JSX.Element {
  return (
    <svg
      aria-hidden="true"
      width="18"
      height="18"
      viewBox="0 0 18 18"
      fill="none"
      className="shrink-0 text-[#9BB8FF]"
    >
      <rect
        x="1.5"
        y="1.5"
        width="15"
        height="15"
        rx="4"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M5.5 9H12.5M9 5.5V12.5"
        stroke="#F8FAFC"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function LandingNavbar({
  onLaunchDemo,
}: LandingNavbarProps): React.JSX.Element {
  return (
    <header className="sticky top-0 z-50 h-14 bg-[#03040A]/80 backdrop-blur-md border-b border-white/[0.06]">
      <div className="max-w-6xl mx-auto px-6 h-full flex items-center justify-between gap-4">
        <Link
          href="/"
          className="inline-flex items-center gap-2.5 text-sm font-medium tracking-tight text-[#F8FAFC] shrink-0"
        >
          <LandingBrandMark />
          <span>Churn-Rescue</span>
        </Link>

        <nav
          aria-label="Primary navigation"
          className="hidden md:flex items-center gap-8 text-xs font-medium text-[#8B95B0]"
        >
          <a
            href="#architecture"
            className="hover:text-[#F8FAFC] transition-colors"
          >
            Architecture
          </a>
          <a
            href="#guardrails"
            className="hover:text-[#F8FAFC] transition-colors"
          >
            Guardrails
          </a>
          <a
            href="#live-preview"
            onClick={(e) => {
              e.preventDefault();
              onLaunchDemo();
            }}
            className="hover:text-[#F8FAFC] transition-colors"
          >
            Live Preview
          </a>
          <a
            href="#workflow"
            className="hover:text-[#F8FAFC] transition-colors"
          >
            Workflow
          </a>
        </nav>

        <div className="flex items-center gap-3 shrink-0">
          <Link
            href="/login"
            className="text-xs font-medium text-[#8B95B0] hover:text-[#F8FAFC] transition-colors px-2 py-1"
          >
            Sign in
          </Link>
          <Link
            href="/dashboard"
            className="inline-flex h-8 items-center rounded-lg bg-white/[0.06] border border-white/[0.12] px-3.5 text-xs font-medium text-[#F8FAFC] hover:bg-white/[0.11] hover:border-white/20 transition-colors"
          >
            Open Dashboard
          </Link>
        </div>
      </div>
    </header>
  );
}
