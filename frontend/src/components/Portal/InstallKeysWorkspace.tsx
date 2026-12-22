"use client";

import {
  Activity,
  AlertCircle,
  AlertTriangle,
  Bot,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileDown,
  FlaskConical,
  Globe,
  KeyRound,
  LifeBuoy,
  Lock,
  MessageSquare,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";
import React, {
  useCallback,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from "react";
import {
  downloadRotatedCredentialJson,
  type RotatedCredentialType,
} from "@/lib/credential-download";
import {
  buildAiAgentInstallPrompt,
  buildDeveloperSlackMessage,
  downloadDeveloperGuideMarkdown,
} from "@/lib/install-guides";
import {
  buildEmbedInstallSnippet,
  buildNextJsReactSnippet,
  buildNodeSigningSnippet,
  buildPythonSigningSnippet,
  MAX_ALLOWED_ORIGINS,
  normalizeAndValidateOrigin,
} from "@/lib/install-snippets";
import type {
  ApiKeyRotateResponse,
  PortalInstallStatusResponse,
  PortalTenantResponse,
  SigningSecretRotateResponse,
} from "@/lib/portal-types";
import { LivePreviewModal } from "./LivePreviewModal";
import { usePortalWorkspace } from "./PortalWorkspaceContext";

interface SettingsFormState {
  company_name: string;
  allowed_origins: string[];
  require_signed_customer_tokens: boolean;
}

type RotationModalState =
  | {
      stage: "confirm";
      credentialType: RotatedCredentialType;
    }
  | {
      stage: "rotating";
      credentialType: RotatedCredentialType;
    }
  | {
      stage: "reveal";
      credentialType: RotatedCredentialType;
      secretValue: string;
      prefix: string;
      rotatedAt: string;
    };

type SigningSnippetLang = "node" | "python";
type EmbedFrameworkTab = "nextjs" | "html";

function extractFastApiError(payload: unknown): string {
  if (typeof payload === "object" && payload !== null) {
    const record = payload as Record<string, unknown>;
    if (typeof record.detail === "string" && record.detail.trim()) {
      return record.detail;
    }
    if (Array.isArray(record.detail) && record.detail.length > 0) {
      const first = record.detail[0];
      if (
        typeof first === "object" &&
        first !== null &&
        typeof (first as Record<string, unknown>).msg === "string"
      ) {
        return (first as Record<string, unknown>).msg as string;
      }
    }
  }
  return "Request failed. Please verify your inputs and try again.";
}

function toSettingsForm(tenant: PortalTenantResponse): SettingsFormState {
  return {
    company_name: tenant.company_name,
    allowed_origins: [...tenant.allowed_origins],
    require_signed_customer_tokens: tenant.require_signed_customer_tokens,
  };
}

function serializeSettings(form: SettingsFormState): string {
  return JSON.stringify({
    company_name: form.company_name.trim(),
    allowed_origins: form.allowed_origins,
    require_signed_customer_tokens: form.require_signed_customer_tokens,
  });
}

function formatUtcTimestamp(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso;
  }
  const yyyy = parsed.getUTCFullYear();
  const mm = String(parsed.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(parsed.getUTCDate()).padStart(2, "0");
  const hh = String(parsed.getUTCHours()).padStart(2, "0");
  const min = String(parsed.getUTCMinutes()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd} ${hh}:${min} UTC`;
}

function getDiagnosticFixHint(code: string): string {
  switch (code) {
    case "ORIGIN_NOT_ALLOWED":
      return "Add the exact origin shown above to Allowed Origins below and click Save Origin Settings.";
    case "MISSING_CUSTOMER_SIGNATURE":
      return "Mint customerSignature and signatureExpiresAt on your backend and pass both into window.ChurnRescue.init().";
    case "SIGNATURE_EXPIRED":
      return "Customer token exceeded the TTL window. Use Unix epoch seconds (UTC) and keep TTL <= 3600s.";
    case "INVALID_CUSTOMER_SIGNATURE":
      return "Verify CHURN_RESCUE_SIGNING_SECRET matches your current cr_sig_... secret and signs UTF-8 '{stripeCustomerId}:{expiresAt}' in lowercase hex.";
    default:
      return "Inspect your Allowed Origins and HMAC signing configuration below, then retry.";
  }
}

function resolveConciergeLink(): { href: string; external: boolean } {
  const configured = process.env.NEXT_PUBLIC_INSTALL_HELP_URL?.trim();
  if (configured) {
    try {
      const parsed = new URL(configured);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        return { href: parsed.toString(), external: true };
      }
    } catch {
      // Fall back to mailto below if env var is malformed
    }
  }
  return {
    href: "mailto:support@churn-rescue.com?subject=Help%20installing%20Churn-Rescue",
    external: false,
  };
}

const NOOP_SUBSCRIBE = (): (() => void) => () => {};

function getClientScriptOrigin(): string {
  const configured = process.env.NEXT_PUBLIC_APP_URL?.trim().replace(
    /\/+$/,
    ""
  );
  if (configured) {
    return configured;
  }
  return window.location.origin;
}

function getServerScriptOrigin(): string {
  return (
    process.env.NEXT_PUBLIC_APP_URL?.trim().replace(/\/+$/, "") ||
    "https://app.churnrescue.com"
  );
}

function InstallSkeleton(): React.JSX.Element {
  return (
    <div className="space-y-6">
      <div className="h-40 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
      <div className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 p-6 space-y-4">
        <div className="h-4 w-48 rounded bg-white/10 animate-pulse" />
        <div className="h-10 w-full rounded-lg bg-[#050814]/80 animate-pulse" />
        <div className="h-16 w-full rounded-xl bg-[#050814]/80 animate-pulse" />
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="h-44 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
        <div className="h-44 rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 animate-pulse" />
      </div>
    </div>
  );
}

interface CopyButtonProps {
  text: string;
  label?: string;
}

function CopyCodeButton({
  text,
  label = "Copy",
}: CopyButtonProps): React.JSX.Element {
  const [copied, setCopied] = useState<boolean>(false);

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable in non-secure context
    }
  }, [text]);

  return (
    <button
      type="button"
      onClick={() => void handleCopy()}
      className="inline-flex items-center gap-1.5 rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 font-mono text-[11px] text-slate-200 hover:bg-white/[0.08] transition-colors cursor-pointer shrink-0"
    >
      {copied ? (
        <>
          <Check className="h-3.5 w-3.5 text-emerald-400" />
          <span>Copied</span>
        </>
      ) : (
        <>
          <Copy className="h-3.5 w-3.5" />
          <span>{label}</span>
        </>
      )}
    </button>
  );
}

export function InstallKeysWorkspace(): React.JSX.Element {
  const { refreshWorkspace } = usePortalWorkspace();
  const [tenant, setTenant] = useState<PortalTenantResponse | null>(null);
  const [savedForm, setSavedForm] = useState<SettingsFormState | null>(null);
  const [form, setForm] = useState<SettingsFormState | null>(null);

  const [installStatus, setInstallStatus] =
    useState<PortalInstallStatusResponse | null>(null);
  const [installStatusLoading, setInstallStatusLoading] =
    useState<boolean>(true);
  const [installStatusRefreshing, setInstallStatusRefreshing] =
    useState<boolean>(false);
  const [installStatusError, setInstallStatusError] = useState<string | null>(
    null
  );

  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [originInput, setOriginInput] = useState<string>("");
  const [originInputError, setOriginInputError] = useState<string | null>(null);
  const [companyError, setCompanyError] = useState<string | null>(null);
  const [isSavingSettings, setIsSavingSettings] = useState<boolean>(false);
  const [settingsError, setSettingsError] = useState<string | null>(null);
  const [settingsSavedMsg, setSettingsSavedMsg] = useState<string | null>(null);

  const [rotationModal, setRotationModal] =
    useState<RotationModalState | null>(null);
  const [rotationError, setRotationError] = useState<string | null>(null);
  const [downloadedJson, setDownloadedJson] = useState<boolean>(false);

  const [previewOpen, setPreviewOpen] = useState<boolean>(false);
  const [copiedPrompt, setCopiedPrompt] = useState<boolean>(false);
  const [copiedSlack, setCopiedSlack] = useState<boolean>(false);
  const [downloadedGuide, setDownloadedGuide] = useState<boolean>(false);

  const [signingLang, setSigningLang] = useState<SigningSnippetLang>("node");
  const [embedTab, setEmbedTab] = useState<EmbedFrameworkTab>("nextjs");

  const scriptOrigin = useSyncExternalStore(
    NOOP_SUBSCRIBE,
    getClientScriptOrigin,
    getServerScriptOrigin
  );

  const fetchTenant = useCallback(async (): Promise<{
    data: PortalTenantResponse | null;
    error: string | null;
  }> => {
    try {
      const res = await fetch("/api/portal/tenant", {
        method: "GET",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        return { data: null, error: extractFastApiError(payload) };
      }
      return { data: payload as PortalTenantResponse, error: null };
    } catch {
      return {
        data: null,
        error: "Network error while loading install & key settings.",
      };
    }
  }, []);

  const fetchInstallStatus = useCallback(async (): Promise<{
    data: PortalInstallStatusResponse | null;
    error: string | null;
  }> => {
    try {
      const res = await fetch("/api/portal/install-status", {
        method: "GET",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        return { data: null, error: extractFastApiError(payload) };
      }
      return { data: payload as PortalInstallStatusResponse, error: null };
    } catch {
      return {
        data: null,
        error: "Network error while checking installation status.",
      };
    }
  }, []);

  useEffect(() => {
    let active = true;
    void Promise.all([fetchTenant(), fetchInstallStatus()]).then(
      ([tenantResult, statusResult]) => {
        if (!active) {
          return;
        }
        if (tenantResult.data) {
          const nextForm = toSettingsForm(tenantResult.data);
          setTenant(tenantResult.data);
          setSavedForm(nextForm);
          setForm(nextForm);
          setLoadError(null);
        } else {
          setLoadError(tenantResult.error ?? "Unable to load workspace settings.");
        }
        setIsLoading(false);

        setInstallStatus(statusResult.data);
        setInstallStatusError(statusResult.error);
        setInstallStatusLoading(false);
      }
    );
    return () => {
      active = false;
    };
  }, [fetchInstallStatus, fetchTenant]);

  const handleCheckInstallStatus = useCallback(() => {
    if (installStatus) {
      setInstallStatusRefreshing(true);
    } else {
      setInstallStatusLoading(true);
    }
    setInstallStatusError(null);
    void fetchInstallStatus().then(({ data, error }) => {
      if (data) {
        setInstallStatus(data);
      }
      setInstallStatusError(error);
      setInstallStatusLoading(false);
      setInstallStatusRefreshing(false);
    });
  }, [fetchInstallStatus, installStatus]);

  const handleRetryLoad = useCallback(() => {
    setIsLoading(true);
    setLoadError(null);
    void fetchTenant().then(({ data, error }) => {
      if (data) {
        const nextForm = toSettingsForm(data);
        setTenant(data);
        setSavedForm(nextForm);
        setForm(nextForm);
        setLoadError(null);
      } else {
        setLoadError(error ?? "Unable to load workspace settings.");
      }
      setIsLoading(false);
    });
    handleCheckInstallStatus();
  }, [fetchTenant, handleCheckInstallStatus]);

  const isDirty = useMemo(() => {
    if (!form || !savedForm) {
      return false;
    }
    return serializeSettings(form) !== serializeSettings(savedForm);
  }, [form, savedForm]);

  const handleAddOrigin = useCallback(() => {
    if (!form) {
      return;
    }
    if (form.allowed_origins.length >= MAX_ALLOWED_ORIGINS) {
      setOriginInputError(
        `Maximum of ${MAX_ALLOWED_ORIGINS} allowed origins reached.`
      );
      return;
    }

    const { origin, error } = normalizeAndValidateOrigin(originInput);
    if (error || !origin) {
      setOriginInputError(error ?? "Invalid origin.");
      return;
    }

    if (form.allowed_origins.includes(origin)) {
      setOriginInputError("This origin is already in your allowlist.");
      return;
    }

    setOriginInputError(null);
    setSettingsSavedMsg(null);
    setSettingsError(null);
    setOriginInput("");
    setForm((prev) =>
      prev
        ? {
            ...prev,
            allowed_origins: [...prev.allowed_origins, origin],
          }
        : prev
    );
  }, [form, originInput]);

  const handleRemoveOrigin = useCallback((target: string) => {
    setSettingsSavedMsg(null);
    setSettingsError(null);
    setOriginInputError(null);
    setForm((prev) =>
      prev
        ? {
            ...prev,
            allowed_origins: prev.allowed_origins.filter((o) => o !== target),
          }
        : prev
    );
  }, []);

  const handleDiscardSettings = useCallback(() => {
    if (!savedForm) {
      return;
    }
    setForm(savedForm);
    setOriginInput("");
    setOriginInputError(null);
    setCompanyError(null);
    setSettingsError(null);
    setSettingsSavedMsg(null);
  }, [savedForm]);

  const handleSaveSettings = useCallback(
    async (e: React.FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      if (!form || !isDirty || isSavingSettings) {
        return;
      }

      const trimmedCompany = form.company_name.trim();
      if (trimmedCompany.length < 2 || trimmedCompany.length > 255) {
        setCompanyError("Company Name must be between 2 and 255 characters.");
        return;
      }

      setCompanyError(null);
      setSettingsError(null);
      setSettingsSavedMsg(null);
      setIsSavingSettings(true);

      try {
        const res = await fetch("/api/portal/tenant", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            company_name: trimmedCompany,
            allowed_origins: form.allowed_origins,
            require_signed_customer_tokens:
              form.require_signed_customer_tokens,
          }),
          cache: "no-store",
        });

        const payload: unknown = await res.json().catch(() => null);
        if (!res.ok) {
          setSettingsError(extractFastApiError(payload));
          return;
        }

        const updated = payload as PortalTenantResponse;
        const nextForm = toSettingsForm(updated);
        setTenant(updated);
        setSavedForm(nextForm);
        setForm(nextForm);
        setSettingsSavedMsg("Origin & embed settings saved");
        await refreshWorkspace();
        handleCheckInstallStatus();
      } catch {
        setSettingsError("Network error while saving origin settings.");
      } finally {
        setIsSavingSettings(false);
      }
    },
    [form, handleCheckInstallStatus, isDirty, isSavingSettings, refreshWorkspace]
  );

  const openRotateModal = useCallback(
    (credentialType: RotatedCredentialType) => {
      setRotationError(null);
      setDownloadedJson(false);
      setRotationModal({ stage: "confirm", credentialType });
    },
    []
  );

  const closeRotateModal = useCallback(() => {
    setRotationError(null);
    setDownloadedJson(false);
    setRotationModal(null);
  }, []);

  const handleConfirmRotation = useCallback(async () => {
    if (!rotationModal || rotationModal.stage !== "confirm") {
      return;
    }

    const { credentialType } = rotationModal;
    setRotationError(null);
    setRotationModal({ stage: "rotating", credentialType });

    const endpoint =
      credentialType === "api_key"
        ? "/api/portal/api-key/rotate"
        : "/api/portal/signing-secret/rotate";

    try {
      const res = await fetch(endpoint, {
        method: "POST",
        cache: "no-store",
      });
      const payload: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        setRotationError(extractFastApiError(payload));
        setRotationModal({ stage: "confirm", credentialType });
        return;
      }

      if (credentialType === "api_key") {
        const rotated = payload as ApiKeyRotateResponse;
        setTenant((prev) =>
          prev
            ? {
                ...prev,
                api_key_prefix: rotated.api_key_prefix,
                updated_at: rotated.rotated_at,
              }
            : prev
        );
        setRotationModal({
          stage: "reveal",
          credentialType: "api_key",
          secretValue: rotated.api_key,
          prefix: rotated.api_key_prefix,
          rotatedAt: rotated.rotated_at,
        });
      } else {
        const rotated = payload as SigningSecretRotateResponse;
        setTenant((prev) =>
          prev
            ? {
                ...prev,
                signing_secret_prefix: rotated.signing_secret_prefix,
                updated_at: rotated.rotated_at,
              }
            : prev
        );
        setRotationModal({
          stage: "reveal",
          credentialType: "signing_secret",
          secretValue: rotated.signing_secret,
          prefix: rotated.signing_secret_prefix,
          rotatedAt: rotated.rotated_at,
        });
      }

      await refreshWorkspace();
    } catch {
      setRotationError("Network error while rotating credential.");
      setRotationModal({ stage: "confirm", credentialType });
    }
  }, [refreshWorkspace, rotationModal]);

  const handleDownloadRotatedJson = useCallback(() => {
    if (!tenant || !rotationModal || rotationModal.stage !== "reveal") {
      return;
    }
    downloadRotatedCredentialJson({
      company_name: tenant.company_name,
      tenant_id: tenant.id,
      credential_type: rotationModal.credentialType,
      secret_value: rotationModal.secretValue,
      rotated_at: rotationModal.rotatedAt,
    });
    setDownloadedJson(true);
    window.setTimeout(() => setDownloadedJson(false), 2500);
  }, [rotationModal, tenant]);

  const effectiveSignedTokens =
    form?.require_signed_customer_tokens ??
    tenant?.require_signed_customer_tokens ??
    true;

  const effectiveAllowedOrigins = useMemo(
    () => form?.allowed_origins ?? tenant?.allowed_origins ?? [],
    [form?.allowed_origins, tenant?.allowed_origins]
  );

  const guideContext = useMemo(
    () => ({
      companyName:
        form?.company_name.trim() || tenant?.company_name || "Your Workspace",
      scriptOrigin,
      allowedOrigins: effectiveAllowedOrigins,
      apiKeyPrefix: tenant?.api_key_prefix ?? null,
      requireSignedTokens: effectiveSignedTokens,
    }),
    [
      effectiveAllowedOrigins,
      effectiveSignedTokens,
      form?.company_name,
      scriptOrigin,
      tenant?.api_key_prefix,
      tenant?.company_name,
    ]
  );

  const handleCopyAiPrompt = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(
        buildAiAgentInstallPrompt(guideContext)
      );
      setCopiedPrompt(true);
      window.setTimeout(() => setCopiedPrompt(false), 2200);
    } catch {
      // Clipboard unavailable
    }
  }, [guideContext]);

  const handleCopySlackHandoff = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(
        buildDeveloperSlackMessage(guideContext)
      );
      setCopiedSlack(true);
      window.setTimeout(() => setCopiedSlack(false), 2200);
    } catch {
      // Clipboard unavailable
    }
  }, [guideContext]);

  const handleDownloadDevGuide = useCallback(() => {
    downloadDeveloperGuideMarkdown(guideContext);
    setDownloadedGuide(true);
    window.setTimeout(() => setDownloadedGuide(false), 2200);
  }, [guideContext]);

  const signingSnippet = useMemo(
    () =>
      signingLang === "node"
        ? buildNodeSigningSnippet()
        : buildPythonSigningSnippet(),
    [signingLang]
  );

  const embedSnippet = useMemo(() => {
    const opts = {
      scriptOrigin,
      apiKeyPrefix: tenant?.api_key_prefix ?? null,
      requireSignedTokens: effectiveSignedTokens,
    };
    return embedTab === "nextjs"
      ? buildNextJsReactSnippet(opts)
      : buildEmbedInstallSnippet(opts);
  }, [embedTab, effectiveSignedTokens, scriptOrigin, tenant?.api_key_prefix]);

  const conciergeLink = useMemo(() => resolveConciergeLink(), []);

  if (isLoading) {
    return <InstallSkeleton />;
  }

  if (loadError || !tenant || !form || !savedForm) {
    return (
      <div className="rounded-2xl border border-red-900/50 bg-red-950/20 p-6 space-y-4 max-w-lg">
        <div className="flex items-center gap-2 text-xs font-medium text-red-300">
          <AlertCircle className="h-4 w-4 text-red-400 shrink-0" />
          <span>Unable to load install &amp; key settings</span>
        </div>
        <p className="text-xs text-[#8B95B0] leading-relaxed">
          {loadError ?? "Tenant configuration unavailable."}
        </p>
        <button
          type="button"
          onClick={handleRetryLoad}
          className="inline-flex items-center gap-1.5 h-9 rounded-md bg-white px-3.5 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  const lastDiagnosticError = installStatus?.last_error ?? null;

  return (
    <div className="space-y-6">
      {/* Top Card: Live Installation Verification & Diagnostic Card */}
      <section className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] p-5 sm:p-6 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <Activity className="h-4 w-4 text-[#7EA6FF]" />
              <h2 className="text-sm font-semibold text-[#F8FAFC]">
                Installation Verification &amp; Live Diagnostics
              </h2>
              {installStatusLoading ? (
                <span className="rounded-full border border-white/[0.10] bg-[#050814] px-2.5 py-0.5 font-mono text-[10px] text-[#8B95B0]">
                  Checking...
                </span>
              ) : installStatus?.verified ? (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-[10px] text-emerald-300">
                  <CheckCircle2 className="h-3 w-3" />
                  <span>Installed &amp; Verified</span>
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 font-mono text-[10px] text-amber-300">
                  <span>Waiting for first event</span>
                </span>
              )}
            </div>
            <p className="text-xs text-[#8B95B0]">
              {installStatus?.verified
                ? `Detected ${installStatus.total_sessions.toLocaleString("en-US")} live cancel session${installStatus.total_sessions === 1 ? "" : "s"}${installStatus.last_session_at ? ` · Last event ${formatUtcTimestamp(installStatus.last_session_at)}` : ""}.`
                : "Test your configured AI policies in the sandbox modal below or trigger a cancel flow from an allowlisted origin."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <button
              type="button"
              onClick={handleCheckInstallStatus}
              disabled={installStatusRefreshing || installStatusLoading}
              className="inline-flex items-center gap-1.5 h-9 rounded-md border border-white/10 bg-white/[0.04] px-3 text-xs font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${
                  installStatusRefreshing || installStatusLoading
                    ? "animate-spin"
                    : ""
                }`}
              />
              <span>Check Status</span>
            </button>
            <button
              type="button"
              onClick={() => setPreviewOpen(true)}
              className="inline-flex items-center gap-1.5 h-9 rounded-md bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
            >
              <FlaskConical className="h-3.5 w-3.5" />
              <span>Preview My Live Retention Modal</span>
            </button>
          </div>
        </div>

        {installStatusError && (
          <div className="rounded-xl border border-red-900/50 bg-red-950/20 px-4 py-3 flex items-center gap-2 text-xs text-red-200">
            <AlertCircle className="h-4 w-4 text-red-400 shrink-0" />
            <span>{installStatusError}</span>
          </div>
        )}

        {lastDiagnosticError && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex items-center gap-2 text-xs font-semibold text-amber-200">
                <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
                <span>Latest Install Failure</span>
                <span className="rounded border border-amber-500/30 bg-[#050814] px-2 py-0.5 font-mono text-[10px] text-amber-300">
                  {lastDiagnosticError.code}
                </span>
              </div>
              <span className="font-mono text-[11px] text-amber-200/75 tabular-nums">
                {formatUtcTimestamp(lastDiagnosticError.occurred_at)}
              </span>
            </div>
            <p className="text-xs text-slate-200">{lastDiagnosticError.message}</p>
            {lastDiagnosticError.origin && (
              <div className="font-mono text-[11px] text-slate-300 break-all">
                Origin: {lastDiagnosticError.origin}
              </div>
            )}
            <div className="rounded-lg border border-white/[0.08] bg-[#050814]/85 px-3 py-2 text-[11px] text-slate-300">
              <span className="font-semibold text-[#F8FAFC]">Fix: </span>
              {getDiagnosticFixHint(lastDiagnosticError.code)}
            </div>
          </div>
        )}
      </section>

      {/* AI Prompt & Developer Handoff Bar */}
      <section className="rounded-2xl border border-white/[0.08] bg-[#090F22]/75 shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div className="space-y-1">
          <div className="text-xs font-semibold text-[#F8FAFC]">
            Zero-Friction Install Handoff
          </div>
          <p className="text-[11px] text-[#8B95B0] leading-relaxed">
            Hand off exact snippets without leaking plaintext keys. Transfer{" "}
            <code className="font-mono text-slate-200">cr_sig_...</code> via a
            secrets manager (1Password / Vault) — never paste secrets into chat.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => void handleCopyAiPrompt()}
            className="inline-flex items-center gap-1.5 h-9 rounded-md bg-white px-3.5 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
          >
            {copiedPrompt ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-600" />
                <span>Copied Prompt</span>
              </>
            ) : (
              <>
                <Bot className="h-3.5 w-3.5" />
                <span>Copy AI Install Prompt</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={handleDownloadDevGuide}
            className="inline-flex items-center gap-1.5 h-9 rounded-md border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-100 hover:bg-white/[0.08] transition-colors cursor-pointer"
          >
            {downloadedGuide ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                <span>Downloaded Guide</span>
              </>
            ) : (
              <>
                <FileDown className="h-3.5 w-3.5" />
                <span>Download Dev Guide (.md)</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={() => void handleCopySlackHandoff()}
            className="inline-flex items-center gap-1.5 h-9 rounded-md border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-100 hover:bg-white/[0.08] transition-colors cursor-pointer"
          >
            {copiedSlack ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                <span>Copied Slack Handoff</span>
              </>
            ) : (
              <>
                <MessageSquare className="h-3.5 w-3.5" />
                <span>Copy Slack Handoff</span>
              </>
            )}
          </button>
        </div>
      </section>

      {/* Section A: Allowed Origins & Embed Security */}
      <form
        onSubmit={(e) => void handleSaveSettings(e)}
        className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] p-5 sm:p-6 space-y-5"
        noValidate
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="inline-flex items-center gap-2 text-sm font-semibold text-[#F8FAFC]">
              <Globe className="h-4 w-4 text-[#7EA6FF]" />
              <h2>Allowed Origins &amp; Embed Security</h2>
            </div>
            <p className="text-xs text-[#8B95B0]">
              Only requests from these exact origins can initiate retention
              sessions with your embed API key.
            </p>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            {isDirty && (
              <button
                type="button"
                onClick={handleDiscardSettings}
                disabled={isSavingSettings}
                className="inline-flex items-center gap-1.5 h-9 rounded-md border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Discard</span>
              </button>
            )}
            <button
              type="submit"
              disabled={!isDirty || isSavingSettings}
              className="inline-flex items-center gap-1.5 h-9 rounded-md bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
            >
              {isSavingSettings ? "Saving..." : "Save Origin Settings"}
            </button>
          </div>
        </div>

        {settingsSavedMsg && (
          <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 flex items-center gap-2.5 text-xs text-emerald-200">
            <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
            <span className="font-medium">{settingsSavedMsg}</span>
          </div>
        )}

        {settingsError && (
          <div className="rounded-xl border border-red-900/60 bg-red-950/30 px-4 py-3 flex items-start gap-2.5 text-xs text-red-200">
            <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
            <span>{settingsError}</span>
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-12 gap-4">
          <div className="md:col-span-5 space-y-1.5">
            <label
              htmlFor="install_company_name"
              className="block text-xs font-medium text-slate-200"
            >
              Workspace Name
            </label>
            <input
              id="install_company_name"
              type="text"
              minLength={2}
              maxLength={255}
              value={form.company_name}
              onChange={(e) => {
                setCompanyError(null);
                setSettingsSavedMsg(null);
                setSettingsError(null);
                setForm((prev) =>
                  prev ? { ...prev, company_name: e.target.value } : prev
                );
              }}
              className="w-full h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 text-xs text-slate-100 placeholder:text-[#8B95B0]/60 focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
            />
            {companyError && (
              <p className="text-[11px] text-red-400">{companyError}</p>
            )}
          </div>

          <div className="md:col-span-7 space-y-1.5">
            <label
              htmlFor="add_allowed_origin"
              className="block text-xs font-medium text-slate-200"
            >
              Add Allowed Origin{" "}
              <span className="text-[#8B95B0] font-normal">
                (e.g. https://app.example.com or http://localhost:3000)
              </span>
            </label>
            <div className="flex items-center gap-2">
              <input
                id="add_allowed_origin"
                type="url"
                value={originInput}
                onChange={(e) => {
                  setOriginInputError(null);
                  setOriginInput(e.target.value);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    handleAddOrigin();
                  }
                }}
                placeholder="https://app.yourcompany.com"
                className="flex-1 h-10 rounded-lg border border-white/[0.10] bg-[#050814] px-3 font-mono text-xs text-slate-100 placeholder:text-[#8B95B0]/60 focus:outline-none focus:border-[#3B66FF] focus:ring-1 focus:ring-[#3B66FF]/40"
              />
              <button
                type="button"
                onClick={handleAddOrigin}
                className="inline-flex items-center gap-1.5 h-10 rounded-lg border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-100 hover:bg-white/[0.08] transition-colors cursor-pointer shrink-0"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Add</span>
              </button>
            </div>
            {originInputError && (
              <p className="text-[11px] text-red-400">{originInputError}</p>
            )}
          </div>
        </div>

        {/* Allowlisted Origins Pills */}
        <div className="space-y-2">
          <div className="flex items-center justify-between text-[11px] text-[#8B95B0]">
            <span>
              Allowlisted Origins ({form.allowed_origins.length}/
              {MAX_ALLOWED_ORIGINS})
            </span>
          </div>
          {form.allowed_origins.length === 0 ? (
            <div className="rounded-xl border border-amber-500/25 bg-amber-500/5 px-4 py-3 text-xs text-amber-200/90">
              No origins allowlisted yet — browser embed calls will be rejected
              with HTTP 403 until you add and save at least one origin.
            </div>
          ) : (
            <div className="flex flex-wrap gap-2">
              {form.allowed_origins.map((origin) => (
                <div
                  key={origin}
                  className="inline-flex items-center gap-2 rounded-lg border border-white/[0.09] bg-[#050814] pl-3 pr-2 py-1.5 font-mono text-xs text-slate-200"
                >
                  <span>{origin}</span>
                  <button
                    type="button"
                    onClick={() => handleRemoveOrigin(origin)}
                    aria-label={`Remove origin ${origin}`}
                    className="rounded p-0.5 text-[#8B95B0] hover:bg-white/[0.08] hover:text-red-300 transition-colors cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Signed Customer Tokens Toggle */}
        <div className="pt-4 border-t border-white/[0.07] flex items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-200">
              <Lock className="h-3.5 w-3.5 text-emerald-400" />
              <span>Require HMAC-Signed Customer Tokens</span>
            </div>
            <p className="text-[11px] text-[#8B95B0] leading-relaxed max-w-2xl">
              Enforces <span className="font-mono text-slate-200">customer_signature</span> and{" "}
              <span className="font-mono text-slate-200">signature_expires_at</span> on{" "}
              <span className="font-mono text-slate-200">POST /api/session/start</span> so
              visitors cannot spoof another customer&apos;s Stripe ID.
            </p>
            {!form.require_signed_customer_tokens && (
              <p className="text-[11px] text-amber-300">
                Warning: Unsigned mode allows raw customer IDs and should only
                be used temporarily in local staging.
              </p>
            )}
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={form.require_signed_customer_tokens}
            aria-label="Require HMAC-signed customer tokens"
            onClick={() => {
              setSettingsSavedMsg(null);
              setSettingsError(null);
              setForm((prev) =>
                prev
                  ? {
                      ...prev,
                      require_signed_customer_tokens:
                        !prev.require_signed_customer_tokens,
                    }
                  : prev
              );
            }}
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors cursor-pointer ${
              form.require_signed_customer_tokens
                ? "border-emerald-500/40 bg-emerald-500/20"
                : "border-white/15 bg-[#050814]"
            }`}
          >
            <span
              className={`inline-block h-4 w-4 rounded-full transition-transform ${
                form.require_signed_customer_tokens
                  ? "translate-x-5.5 bg-emerald-300"
                  : "translate-x-1 bg-[#8B95B0]"
              }`}
            />
          </button>
        </div>
      </form>

      {/* Section B: Dual Credentials & One-Time Rotation Cards */}
      <section
        aria-label="Workspace credentials"
        className="grid grid-cols-1 md:grid-cols-2 gap-4"
      >
        {/* Card 1: Public Embed API Key */}
        <div className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] p-5 sm:p-6 flex flex-col justify-between gap-5">
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="inline-flex items-center gap-2 text-xs font-semibold text-[#F8FAFC]">
                <KeyRound className="h-4 w-4 text-[#7EA6FF]" />
                <span>Public Embed API Key</span>
              </div>
              <span className="rounded-md border border-white/10 bg-[#050814] px-2 py-0.5 font-mono text-[10px] text-[#8B95B0]">
                Client Safe
              </span>
            </div>

            <p className="text-xs text-[#8B95B0] leading-relaxed">
              Public client-side identifier passed to{" "}
              <code className="font-mono text-slate-200">
                window.ChurnRescue.init()
              </code>{" "}
              from allowlisted origins.
            </p>

            <div className="rounded-lg border border-white/[0.08] bg-[#050814] px-3 py-2.5 flex items-center justify-between gap-2">
              <span className="font-mono text-xs text-slate-200">
                {tenant.api_key_prefix
                  ? `${tenant.api_key_prefix}••••••••`
                  : "Not minted"}
              </span>
              <span className="font-mono text-[10px] text-[#8B95B0]">
                hashed at rest
              </span>
            </div>
          </div>

          <div className="flex items-center justify-between gap-3 pt-3 border-t border-white/[0.07]">
            <span className="text-[11px] text-[#8B95B0]">
              One-time plaintext reveal on rotation
            </span>
            <button
              type="button"
              onClick={() => openRotateModal("api_key")}
              className="inline-flex items-center gap-1.5 h-8 rounded-md border border-red-900/60 bg-red-950/30 px-3 text-xs font-medium text-red-200 hover:bg-red-950/60 transition-colors cursor-pointer shrink-0"
            >
              <RefreshCw className="h-3 w-3" />
              <span>Rotate API Key</span>
            </button>
          </div>
        </div>

        {/* Card 2: Backend HMAC Signing Secret */}
        <div className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] p-5 sm:p-6 flex flex-col justify-between gap-5">
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="inline-flex items-center gap-2 text-xs font-semibold text-[#F8FAFC]">
                <ShieldCheck className="h-4 w-4 text-emerald-400" />
                <span>Backend HMAC Signing Secret</span>
              </div>
              <span className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] text-amber-300">
                Server Only
              </span>
            </div>

            <p className="text-xs text-[#8B95B0] leading-relaxed">
              Server-only secret for minting HMAC-SHA256 customer tokens — never
              expose this secret in browser code.
            </p>

            <div className="rounded-lg border border-white/[0.08] bg-[#050814] px-3 py-2.5 flex items-center justify-between gap-2">
              <span className="font-mono text-xs text-slate-200">
                {tenant.signing_secret_prefix
                  ? `${tenant.signing_secret_prefix}••••••••`
                  : "Not minted"}
              </span>
              <span className="font-mono text-[10px] text-[#8B95B0]">
                Fernet encrypted
              </span>
            </div>
          </div>

          <div className="flex items-center justify-between gap-3 pt-3 border-t border-white/[0.07]">
            <span className="text-[11px] text-[#8B95B0]">
              One-time plaintext reveal on rotation
            </span>
            <button
              type="button"
              onClick={() => openRotateModal("signing_secret")}
              className="inline-flex items-center gap-1.5 h-8 rounded-md border border-white/10 bg-white/[0.04] px-3 text-xs font-medium text-slate-100 hover:bg-white/[0.08] transition-colors cursor-pointer shrink-0"
            >
              <RefreshCw className="h-3 w-3" />
              <span>Rotate Signing Secret</span>
            </button>
          </div>
        </div>
      </section>

      {/* Section C: Copy-Paste Integration Snippets */}
      <section className="space-y-4">
        {/* Step 1: Backend Signing Helper */}
        <div className="rounded-2xl border border-white/[0.08] bg-[#050814] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] overflow-hidden">
          <div className="border-b border-white/[0.07] bg-[#080C1B]/95 px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-0.5">
              <div className="inline-flex items-center gap-2 text-xs font-semibold text-[#F8FAFC]">
                <Terminal className="h-3.5 w-3.5 text-[#7EA6FF]" />
                <span>Step 1 · Mint Signed Customer Token on Your Backend</span>
              </div>
              <p className="text-[11px] text-[#8B95B0]">
                Reads{" "}
                <code className="font-mono text-slate-200">
                  CHURN_RESCUE_SIGNING_SECRET
                </code>{" "}
                and signs{" "}
                <code className="font-mono text-slate-200">
                  {`{stripeCustomerId}:{signatureExpiresAt}`}
                </code>{" "}
                with lowercase HMAC-SHA256 hex.
              </p>
            </div>

            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-md border border-white/[0.08] bg-[#050814] p-0.5">
                <button
                  type="button"
                  onClick={() => setSigningLang("node")}
                  className={`rounded px-2.5 py-1 font-mono text-[11px] transition-colors cursor-pointer ${
                    signingLang === "node"
                      ? "bg-[#2548FF] text-white"
                      : "text-[#8B95B0] hover:text-slate-200"
                  }`}
                >
                  Node.js / TS
                </button>
                <button
                  type="button"
                  onClick={() => setSigningLang("python")}
                  className={`rounded px-2.5 py-1 font-mono text-[11px] transition-colors cursor-pointer ${
                    signingLang === "python"
                      ? "bg-[#2548FF] text-white"
                      : "text-[#8B95B0] hover:text-slate-200"
                  }`}
                >
                  Python
                </button>
              </div>
              <CopyCodeButton text={signingSnippet} />
            </div>
          </div>

          <pre className="overflow-x-auto p-5 font-mono text-xs leading-relaxed text-slate-300">
            <code>{signingSnippet}</code>
          </pre>
        </div>

        {/* Step 2: Framework-Specific Bridged Embed Snippet */}
        <div className="rounded-2xl border border-white/[0.08] bg-[#050814] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] overflow-hidden">
          <div className="border-b border-white/[0.07] bg-[#080C1B]/95 px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-0.5">
              <div className="inline-flex items-center gap-2 text-xs font-semibold text-[#F8FAFC]">
                <KeyRound className="h-3.5 w-3.5 text-[#7EA6FF]" />
                <span>Step 2 · Mount the 1.7 KB Embed Script in Your App</span>
              </div>
              <p className="text-[11px] text-[#8B95B0]">
                Tip: Right-click your Cancel button → Inspect in DevTools to grab
                its <code className="font-mono text-slate-200">id</code> or{" "}
                <code className="font-mono text-slate-200">data-testid</code> for{" "}
                <code className="font-mono text-slate-200">cancelSelector</code>.
              </p>
            </div>

            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-md border border-white/[0.08] bg-[#050814] p-0.5">
                <button
                  type="button"
                  onClick={() => setEmbedTab("nextjs")}
                  className={`rounded px-2.5 py-1 font-mono text-[11px] transition-colors cursor-pointer ${
                    embedTab === "nextjs"
                      ? "bg-[#2548FF] text-white"
                      : "text-[#8B95B0] hover:text-slate-200"
                  }`}
                >
                  Next.js / React
                </button>
                <button
                  type="button"
                  onClick={() => setEmbedTab("html")}
                  className={`rounded px-2.5 py-1 font-mono text-[11px] transition-colors cursor-pointer ${
                    embedTab === "html"
                      ? "bg-[#2548FF] text-white"
                      : "text-[#8B95B0] hover:text-slate-200"
                  }`}
                >
                  Plain HTML / Rails / Django
                </button>
              </div>
              <CopyCodeButton text={embedSnippet} />
            </div>
          </div>

          <pre className="overflow-x-auto p-5 font-mono text-xs leading-relaxed text-slate-300">
            <code>{embedSnippet}</code>
          </pre>
        </div>

        {/* Compact 3-Item Pre-Flight Verification Note */}
        <div className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/75 p-5 space-y-2.5">
          <div className="font-mono text-[11px] uppercase tracking-wider text-[#8B95B0]">
            Pre-Flight Verification Checklist
          </div>
          <ol className="space-y-1.5 text-xs text-slate-300 list-decimal list-inside">
            <li>
              Save your exact web app origin in{" "}
              <span className="font-medium text-[#F8FAFC]">Allowed Origins</span>{" "}
              above (requests from unlisted origins return HTTP 403).
            </li>
            <li>
              Store your{" "}
              <code className="font-mono text-slate-100">cr_sig_...</code> signing
              secret strictly in backend env vars (
              <code className="font-mono text-slate-100">
                CHURN_RESCUE_SIGNING_SECRET
              </code>
              ) — never expose it in frontend bundles.
            </li>
            <li>
              Complete Stripe Connect &amp; RaaS billing in{" "}
              <Link
                href="/dashboard/billing"
                className="underline text-[#9BB8FF] hover:text-white"
              >
                Billing &amp; Connect
              </Link>{" "}
              before going live in production.
            </li>
          </ol>
        </div>

        {/* Concierge Install Escape Hatch Footer */}
        <div className="rounded-2xl border border-white/[0.08] bg-[#080C1B]/85 px-5 py-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-lg border border-white/[0.08] bg-[#050814] flex items-center justify-center text-[#7EA6FF] shrink-0">
              <LifeBuoy className="h-4 w-4" />
            </div>
            <p className="text-xs text-slate-300 leading-relaxed">
              Stuck or short on time? Book a free 15-minute screen-share install
              — we&apos;ll wire it with you live.
            </p>
          </div>
          <a
            href={conciergeLink.href}
            {...(conciergeLink.external
              ? { target: "_blank", rel: "noopener noreferrer" }
              : {})}
            className="inline-flex items-center gap-1.5 h-9 rounded-md border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-100 hover:bg-white/[0.08] transition-colors shrink-0"
          >
            <span>Book Free Install Help</span>
            <ExternalLink className="h-3.5 w-3.5" />
          </a>
        </div>
      </section>

      {/* Interactive Policy-Grounded Sandbox Preview Modal */}
      <LivePreviewModal
        isOpen={previewOpen}
        onClose={() => setPreviewOpen(false)}
        companyName={tenant.company_name}
      />

      {/* Rotation Confirmation & One-Time Secret Reveal Modal */}
      {rotationModal && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-xs"
        >
          <div className="max-w-lg w-full rounded-2xl border border-white/[0.10] bg-[#080C1B] p-6 space-y-5 shadow-[0_24px_80px_-24px_rgba(3,4,10,0.95),0_0_60px_-20px_rgba(37,72,255,0.28)]">
            {rotationModal.stage === "reveal" ? (
              <>
                <div className="space-y-2">
                  <div className="inline-flex items-center gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 font-mono text-[11px] text-amber-300">
                    <ShieldAlert className="h-3.5 w-3.5" />
                    <span>One-Time Secret Reveal</span>
                  </div>
                  <h3 className="text-base font-semibold text-[#F8FAFC]">
                    {rotationModal.credentialType === "api_key"
                      ? "Save your new Embed API Key"
                      : "Save your new HMAC Signing Secret"}
                  </h3>
                  <p className="text-xs text-[#8B95B0] leading-relaxed">
                    {rotationModal.credentialType === "api_key"
                      ? "Copy or download this API key now. Your previous key is already revoked and this full key will not be shown again."
                      : "Copy or download this signing secret into your backend environment now. It will not be shown again."}
                  </p>
                </div>

                <div className="rounded-xl border border-white/[0.08] bg-[#050814] p-4 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] text-[#8B95B0]">
                      {rotationModal.credentialType === "api_key"
                        ? "api_key"
                        : "signing_secret"}
                    </span>
                    <CopyCodeButton text={rotationModal.secretValue} />
                  </div>
                  <div className="rounded-lg border border-white/[0.08] bg-[#03040A] px-3 py-2.5 font-mono text-xs text-slate-100 break-all select-all">
                    {rotationModal.secretValue}
                  </div>
                </div>

                <div className="space-y-2.5">
                  <button
                    type="button"
                    onClick={handleDownloadRotatedJson}
                    className="inline-flex w-full h-10 items-center justify-center gap-2 rounded-md border border-white/10 bg-white/[0.04] px-4 text-xs font-medium text-slate-100 hover:bg-white/[0.08] transition-colors cursor-pointer"
                  >
                    {downloadedJson ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-400" />
                        <span>Downloaded JSON</span>
                      </>
                    ) : (
                      <>
                        <Download className="h-3.5 w-3.5" />
                        <span>
                          {rotationModal.credentialType === "api_key"
                            ? "Download key (.json)"
                            : "Download secret (.json)"}
                        </span>
                      </>
                    )}
                  </button>

                  <button
                    type="button"
                    onClick={closeRotateModal}
                    className="inline-flex w-full h-10 items-center justify-center rounded-md bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 transition-colors cursor-pointer"
                  >
                    {rotationModal.credentialType === "api_key"
                      ? "I have saved the new API key"
                      : "I have saved the new signing secret"}
                  </button>
                </div>
              </>
            ) : (
              <>
                <div className="flex items-start justify-between gap-3">
                  <div className="space-y-1.5">
                    <div className="inline-flex items-center gap-2 rounded-md border border-red-900/60 bg-red-950/30 px-2.5 py-1 font-mono text-[11px] text-red-300">
                      <ShieldAlert className="h-3.5 w-3.5" />
                      <span>Confirm Credential Rotation</span>
                    </div>
                    <h3 className="text-base font-semibold text-[#F8FAFC]">
                      {rotationModal.credentialType === "api_key"
                        ? "Rotate Public Embed API Key?"
                        : "Rotate Backend HMAC Signing Secret?"}
                    </h3>
                  </div>
                  <button
                    type="button"
                    onClick={closeRotateModal}
                    disabled={rotationModal.stage === "rotating"}
                    aria-label="Cancel rotation"
                    className="rounded-md p-1 text-[#8B95B0] hover:bg-white/[0.08] hover:text-[#F8FAFC] transition-colors cursor-pointer"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>

                <p className="text-xs text-[#8B95B0] leading-relaxed">
                  {rotationModal.credentialType === "api_key"
                    ? `Your current key (${tenant.api_key_prefix ?? "cr_live_"}...) will stop working immediately across all live embeds until you deploy the newly generated key.`
                    : `Your current signing secret (${tenant.signing_secret_prefix ?? "cr_sig_"}...) will be replaced immediately. Backend servers minting customer signatures with the old secret will be rejected until updated.`}
                </p>

                {rotationError && (
                  <div className="rounded-lg border border-red-900/60 bg-red-950/30 px-3.5 py-2.5 flex items-start gap-2 text-xs text-red-200">
                    <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
                    <span>{rotationError}</span>
                  </div>
                )}

                <div className="flex items-center justify-end gap-2.5 pt-2">
                  <button
                    type="button"
                    onClick={closeRotateModal}
                    disabled={rotationModal.stage === "rotating"}
                    className="h-9 rounded-md border border-white/10 bg-white/[0.04] px-3.5 text-xs font-medium text-slate-200 hover:bg-white/[0.08] disabled:opacity-50 transition-colors cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleConfirmRotation()}
                    disabled={rotationModal.stage === "rotating"}
                    className="inline-flex items-center gap-1.5 h-9 rounded-md bg-white px-4 text-xs font-medium text-[#03040A] hover:bg-slate-100 disabled:opacity-50 transition-colors cursor-pointer"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${
                        rotationModal.stage === "rotating" ? "animate-spin" : ""
                      }`}
                    />
                    <span>
                      {rotationModal.stage === "rotating"
                        ? "Rotating..."
                        : rotationModal.credentialType === "api_key"
                          ? "Rotate API Key"
                          : "Rotate Signing Secret"}
                    </span>
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
