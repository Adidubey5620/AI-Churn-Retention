import Link from "next/link";
import React from "react";

export interface AuthShellProps {
  title: string;
  subtitle: string;
  children: React.ReactNode;
}

export function AuthShell({
  title,
  subtitle,
  children,
}: AuthShellProps): React.JSX.Element {
  return (
    <div className="relative min-h-screen bg-[#03040A] text-[#F8FAFC] antialiased flex flex-col overflow-hidden">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[380px] bg-[radial-gradient(ellipse_65%_45%_at_50%_-10%,rgba(29,58,230,0.24),transparent_72%)]"
      />

      <header className="relative h-14 px-6 flex items-center justify-between max-w-6xl w-full mx-auto">
        <Link
          href="/"
          className="inline-flex items-center gap-2 text-xs font-medium text-[#8B95B0] hover:text-[#F8FAFC] transition-colors"
        >
          <span>← Back to Churn-Rescue</span>
        </Link>

        <Link
          href="/"
          className="inline-flex items-center gap-2 text-xs font-medium tracking-tight text-[#F8FAFC]"
        >
          <svg
            aria-hidden="true"
            width="16"
            height="16"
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
          <span>Churn-Rescue</span>
        </Link>
      </header>

      <main className="relative flex-1 flex flex-col items-center justify-center px-6 py-10">
        <div className="mb-6 text-center space-y-1.5">
          <h1 className="text-xl font-medium tracking-[-0.02em] text-[#F8FAFC]">
            {title}
          </h1>
          <p className="text-xs text-[#8B95B0]">{subtitle}</p>
        </div>

        <div className="flex justify-center w-full">{children}</div>
      </main>
    </div>
  );
}
