"use client";

import React, { createContext, useContext } from "react";
import type {
  AuthMeResponse,
  FounderSummary,
  TenantAuthSummary,
} from "@/lib/portal-types";

export interface PortalWorkspaceContextValue {
  authMe: AuthMeResponse;
  founder: FounderSummary;
  tenant: TenantAuthSummary;
  refreshWorkspace: () => Promise<void>;
}

const PortalWorkspaceContext =
  createContext<PortalWorkspaceContextValue | null>(null);

export interface PortalWorkspaceProviderProps {
  value: PortalWorkspaceContextValue;
  children: React.ReactNode;
}

export function PortalWorkspaceProvider({
  value,
  children,
}: PortalWorkspaceProviderProps): React.JSX.Element {
  return (
    <PortalWorkspaceContext.Provider value={value}>
      {children}
    </PortalWorkspaceContext.Provider>
  );
}

export function usePortalWorkspace(): PortalWorkspaceContextValue {
  const ctx = useContext(PortalWorkspaceContext);
  if (!ctx) {
    throw new Error(
      "usePortalWorkspace must be used inside a provisioned PortalWorkspaceProvider."
    );
  }
  return ctx;
}
