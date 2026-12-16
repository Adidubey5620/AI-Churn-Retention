import React from "react";
import { DashboardNavShell } from "@/components/Portal/DashboardNavShell";

export interface DashboardLayoutProps {
  children: React.ReactNode;
}

export default function DashboardLayout({
  children,
}: DashboardLayoutProps): React.JSX.Element {
  return <DashboardNavShell>{children}</DashboardNavShell>;
}
