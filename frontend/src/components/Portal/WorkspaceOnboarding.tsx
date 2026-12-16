"use client";

import {
  AlertCircle,
  Check,
  Copy,
  Download,
  KeyRound,
  ShieldAlert,
} from "lucide-react";
import React, { useCallback, useState } from "react";
import { downloadWorkspaceCredentialsJson } from "@/lib/credential-download";
import type {
  AuthMeResponse,
  WorkspaceCreateResponse,
} from "@/lib/portal-types";

export interface WorkspaceOnboardingProps {
  onComplete: (authMe: AuthMeResponse) => void;
}

interface SecretRowProps {
  label: string;
  description: string;
  value: string;
}

function SecretRevealRow({
  label,
  description,
  value,
}: SecretRowProps): React.JSX.Element {
  const [copied, setCopied] = useState<boolean>(false);

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable in non-secure context
    }
  }, [value]);

  return (
    <div className="rounded-xl border border-zinc-800/90 bg-zinc-950/70 p-4 space-y-2">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs font-semibold text-zinc-100">{label}</div>
          <p className="text-[11px] text-zinc-400 mt-0.5">{description}</p>
        </div>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-900 px-2.5 py-1 font-mono text-[11px] text-zinc-200 hover:bg-zinc-800 transition-colors cursor-pointer shrink-0"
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
      <div className="rounded-lg border border-zinc-800 bg-[#09090b] px-3 py-2.5 font-mono text-xs text-zinc-100 break-all select-all">
        {value}
      </div>
    </div>
  );
}

function validateOriginInput(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return "App Origin must start with http:// or https://.";
    }
    if (parsed.pathname !== "/" || parsed.search || parsed.hash) {
      return "App Origin must not include a path, query string, or hash.";
    }
    return null;
  } catch {
    return "Enter a valid origin such as https://app.yourcompany.com.";
  }
}

function extractApiErrorDetail(payload: unknown): string {
  if (typeof payload === "object" && payload !== null) {
    const record = payload as Record<string, unknown>;
    if (typeof record.detail === "string" && record.detail.trim()) {
      return record.detail;
    }
  }
  return "Unable to provision workspace. Please try again.";
}

export function WorkspaceOnboarding({
  onComplete,
}: WorkspaceOnboardingProps): React.JSX.Element {
  const [companyName, setCompanyName] = useState<string>("");
  const [allowedOrigin, setAllowedOrigin] = useState<string>("");
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [provisionedResult, setProvisionedResult] =
    useState<WorkspaceCreateResponse | null>(null);
  const [downloadedJson, setDownloadedJson] = useState<boolean>(false);

  const handleSubmit = useCallback(
    async (e: React.FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      const trimmedCompany = companyName.trim();
      if (trimmedCompany.length < 2 || trimmedCompany.length > 255) {
        setErrorMessage("Company Name must be between 2 and 255 characters.");
        return;
      }

      const originError = validateOriginInput(allowedOrigin);
      if (originError) {
        setErrorMessage(originError);
        return;
      }

      setIsSubmitting(true);
      setErrorMessage(null);

      try {
        const res = await fetch("/api/portal/workspace", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            company_name: trimmedCompany,
            ...(allowedOrigin.trim()
              ? { allowed_origin: allowedOrigin.trim() }
              : {}),
          }),
          cache: "no-store",
        });

        const data: unknown = await res.json().catch(() => null);
        if (!res.ok) {
          setErrorMessage(extractApiErrorDetail(data));
          return;
        }

        setProvisionedResult(data as WorkspaceCreateResponse);
      } catch {
        setErrorMessage("Network error while creating workspace.");
      } finally {
        setIsSubmitting(false);
      }
    },
    [allowedOrigin, companyName]
  );

  const handleDownloadJson = useCallback(() => {
    if (!provisionedResult) {
      return;
    }
    downloadWorkspaceCredentialsJson({
      company_name: provisionedResult.tenant.company_name,
      tenant_id: provisionedResult.tenant.id,
      api_key: provisionedResult.api_key,
      signing_secret: provisionedResult.signing_secret,
    });
    setDownloadedJson(true);
    window.setTimeout(() => setDownloadedJson(false), 2500);
  }, [provisionedResult]);

  const handleAcknowledgeSecrets = useCallback(() => {
    if (!provisionedResult) {
      return;
    }
    onComplete({
      provisioned: true,
      clerk_user_id: provisionedResult.founder.clerk_user_id,
      founder: provisionedResult.founder,
      tenant: provisionedResult.tenant,
    });
  }, [onComplete, provisionedResult]);

  if (provisionedResult) {
    return (
      <div className="max-w-xl w-full mx-auto rounded-2xl border border-zinc-800/80 bg-[#0d0d10] p-6 sm:p-8 space-y-6 shadow-[0_24px_80px_-24px_rgba(0,0,0,0.85)]">
        <div className="space-y-2">
          <div className="inline-flex items-center gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 font-mono text-[11px] text-amber-300">
            <ShieldAlert className="h-3.5 w-3.5" />
            <span>One-Time Secret Reveal</span>
          </div>
          <h1 className="text-lg font-semibold tracking-tight text-zinc-50">
            Save your workspace credentials
          </h1>
          <p className="text-xs text-zinc-400 leading-relaxed">
            For security, neither secret is stored in plaintext or shown again
            after you leave this screen. Store both now before continuing to{" "}
            <span className="text-zinc-200 font-medium">
              {provisionedResult.tenant.company_name}
            </span>
            .
          </p>
        </div>

        <div className="space-y-3">
          <SecretRevealRow
            label="API Key (cr_live_...)"
            description="Public client embed identifier passed into window.ChurnRescue.init()."
            value={provisionedResult.api_key}
          />
          <SecretRevealRow
            label="Signing Secret (cr_sig_...)"
            description="Backend-only HMAC-SHA256 secret used to sign customerId:expiresAt tokens."
            value={provisionedResult.signing_secret}
          />
        </div>

        <div className="space-y-2.5">
          <button
            type="button"
            onClick={handleDownloadJson}
            className="inline-flex w-full h-10 items-center justify-center gap-2 rounded-md border border-zinc-800 bg-zinc-900 px-4 text-xs font-medium text-zinc-100 hover:bg-zinc-800 transition-colors cursor-pointer"
          >
            {downloadedJson ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                <span>Downloaded JSON</span>
              </>
            ) : (
              <>
                <Download className="h-3.5 w-3.5" />
                <span>Download keys (.json)</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={handleAcknowledgeSecrets}
            className="inline-flex w-full h-10 items-center justify-center rounded-md bg-zinc-50 px-4 text-xs font-medium text-zinc-950 hover:bg-zinc-200 transition-colors cursor-pointer"
          >
            I have saved both secrets securely
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-lg w-full mx-auto rounded-2xl border border-zinc-800/80 bg-[#0d0d10] p-6 sm:p-8 space-y-6 shadow-[0_24px_80px_-24px_rgba(0,0,0,0.85)]">
      <div className="space-y-2">
        <div className="inline-flex items-center gap-2 rounded-md border border-zinc-800 bg-zinc-900 px-2.5 py-1 font-mono text-[11px] text-zinc-300">
          <KeyRound className="h-3.5 w-3.5" />
          <span>Workspace Setup</span>
        </div>
        <h1 className="text-lg font-semibold tracking-tight text-zinc-50">
          Provision your Churn-Rescue workspace
        </h1>
        <p className="text-xs text-zinc-400 leading-relaxed">
          Create your tenant record to generate your one-time embed API key and
          HMAC customer signing secret.
        </p>
      </div>

      {errorMessage && (
        <div className="rounded-lg border border-red-900/60 bg-red-950/30 px-3.5 py-2.5 flex items-start gap-2.5 text-xs text-red-200">
          <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
          <span>{errorMessage}</span>
        </div>
      )}

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <div className="space-y-1.5">
          <label
            htmlFor="company_name"
            className="block text-xs font-medium text-zinc-300"
          >
            Company Name <span className="text-zinc-500">*</span>
          </label>
          <input
            id="company_name"
            name="company_name"
            type="text"
            required
            minLength={2}
            maxLength={255}
            value={companyName}
            onChange={(e) => setCompanyName(e.target.value)}
            placeholder="Acme SaaS Inc"
            className="w-full h-10 rounded-lg border border-zinc-800 bg-zinc-900/90 px-3 text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:border-zinc-600"
          />
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="allowed_origin"
            className="block text-xs font-medium text-zinc-300"
          >
            App Origin <span className="text-zinc-500">(optional)</span>
          </label>
          <input
            id="allowed_origin"
            name="allowed_origin"
            type="url"
            value={allowedOrigin}
            onChange={(e) => setAllowedOrigin(e.target.value)}
            placeholder="https://app.yourcompany.com"
            className="w-full h-10 rounded-lg border border-zinc-800 bg-zinc-900/90 px-3 font-mono text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:border-zinc-600"
          />
          <p className="text-[11px] text-zinc-500">
            Origin permitted to open your cancellation modal. You can edit this
            later.
          </p>
        </div>

        <button
          type="submit"
          disabled={isSubmitting}
          className="inline-flex w-full h-10 items-center justify-center rounded-md bg-zinc-50 px-4 text-xs font-medium text-zinc-950 hover:bg-zinc-200 disabled:opacity-50 disabled:cursor-not-allowed transition-colors cursor-pointer"
        >
          {isSubmitting ? "Creating workspace..." : "Create Workspace"}
        </button>
      </form>
    </div>
  );
}
