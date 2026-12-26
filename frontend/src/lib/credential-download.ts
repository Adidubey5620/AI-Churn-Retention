export const CREDENTIALS_SECURITY_NOTICE =
  "Store signing_secret only on your backend server to mint HMAC-SHA256 customer tokens. Never expose signing_secret in browser/client code.";

export const ROTATED_API_KEY_SECURITY_NOTICE =
  "This rotated API key replaced your previous embed key immediately. Pass api_key into window.ChurnRescue.init() from an allowed origin.";

export interface WorkspaceCredentialDownloadInput {
  company_name: string;
  tenant_id: string;
  api_key?: string;
  signing_secret?: string;
}

export interface WorkspaceCredentialsExport {
  company_name: string;
  tenant_id: string;
  api_key?: string;
  signing_secret?: string;
  generated_at: string;
  security_notice: string;
}

export type RotatedCredentialType = "api_key" | "signing_secret";

export interface RotatedCredentialDownloadInput {
  company_name: string;
  tenant_id: string;
  credential_type: RotatedCredentialType;
  secret_value: string;
  rotated_at: string;
}

export interface RotatedCredentialExport {
  company_name: string;
  tenant_id: string;
  credential_type: RotatedCredentialType;
  api_key?: string;
  signing_secret?: string;
  rotated_at: string;
  security_notice: string;
}

export function sanitizeWorkspaceSlug(companyName: string): string {
  const slug = companyName
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "workspace";
}

function triggerJsonDownload(filename: string, payload: unknown): string {
  const jsonContent = JSON.stringify(payload, null, 2);
  const blob = new Blob([jsonContent], { type: "application/json" });
  const objectUrl = URL.createObjectURL(blob);

  try {
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    anchor.style.display = "none";
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
  } finally {
    URL.revokeObjectURL(objectUrl);
  }

  return filename;
}

export function downloadWorkspaceCredentialsJson(
  input: WorkspaceCredentialDownloadInput
): string {
  const payload: WorkspaceCredentialsExport = {
    company_name: input.company_name,
    tenant_id: input.tenant_id,
    ...(input.api_key !== undefined ? { api_key: input.api_key } : {}),
    ...(input.signing_secret !== undefined
      ? { signing_secret: input.signing_secret }
      : {}),
    generated_at: new Date().toISOString(),
    security_notice: CREDENTIALS_SECURITY_NOTICE,
  };

  const slug = sanitizeWorkspaceSlug(input.company_name);
  return triggerJsonDownload(`churn-rescue-${slug}-credentials.json`, payload);
}

export function downloadRotatedCredentialJson(
  input: RotatedCredentialDownloadInput
): string {
  const isApiKey = input.credential_type === "api_key";
  const payload: RotatedCredentialExport = {
    company_name: input.company_name,
    tenant_id: input.tenant_id,
    credential_type: input.credential_type,
    ...(isApiKey
      ? { api_key: input.secret_value }
      : { signing_secret: input.secret_value }),
    rotated_at: input.rotated_at,
    security_notice: isApiKey
      ? ROTATED_API_KEY_SECURITY_NOTICE
      : CREDENTIALS_SECURITY_NOTICE,
  };

  const slug = sanitizeWorkspaceSlug(input.company_name);
  const suffix = isApiKey ? "api-key" : "signing-secret";
  return triggerJsonDownload(
    `churn-rescue-${slug}-${suffix}-rotated.json`,
    payload
  );
}
