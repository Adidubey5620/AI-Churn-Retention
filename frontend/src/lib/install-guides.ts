import { sanitizeWorkspaceSlug } from "./credential-download";
import {
  buildEmbedInstallSnippet,
  buildNextJsReactSnippet,
  buildNodeSigningSnippet,
  buildPythonSigningSnippet,
} from "./install-snippets";

export interface InstallGuideContext {
  companyName: string;
  scriptOrigin: string;
  allowedOrigins: string[];
  apiKeyPrefix: string | null;
  requireSignedTokens: boolean;
}

export function buildAiAgentInstallPrompt(
  ctx: InstallGuideContext
): string {
  const keyDisplay = ctx.apiKeyPrefix ? `${ctx.apiKeyPrefix}...` : "cr_live_...";
  const originsText =
    ctx.allowedOrigins.length > 0
      ? ctx.allowedOrigins.join(", ")
      : "(none configured yet — remind me to add our web app origin in /dashboard/install)";

  const hmacSection = ctx.requireSignedTokens
    ? `2. **Backend Token Endpoint (Signed Customer Tokens ENABLED):**
   - Create a server-only endpoint (e.g. \`POST /api/billing/churn-token\`) that reads \`process.env.CHURN_RESCUE_SIGNING_SECRET\` (or \`os.environ["CHURN_RESCUE_SIGNING_SECRET"]\`).
   - Resolve the logged-in user's \`stripeCustomerId\` (\`cus_...\`) strictly on the server—never trust a client-supplied customer ID.
   - Compute \`signatureExpiresAt = Math.floor(Date.now() / 1000) + 900\` (Unix epoch **seconds**, 15 min TTL <= 3600s max).
   - Compute lowercase HMAC-SHA256 hex digest over UTF-8 \`"\${stripeCustomerId}:\${signatureExpiresAt}"\`.
   - Return \`{ customerSignature, signatureExpiresAt }\` to the browser.`
    : `2. **Customer Tokens (Unsigned Staging Mode):**
   - Signed customer tokens are currently disabled on this workspace, though enabling HMAC verification with \`CHURN_RESCUE_SIGNING_SECRET\` is recommended before production launch.`;

  return `Integrate Churn-Rescue into our SaaS billing cancellation flow for "${ctx.companyName}".

### Workspace Configuration (Non-Secret References)
- Embed Script URL: ${ctx.scriptOrigin}/churn-rescue.min.js
- Modal Origin: ${ctx.scriptOrigin}
- Public API Key Prefix: ${keyDisplay} (read full value from env var \`NEXT_PUBLIC_CHURN_RESCUE_API_KEY\`; NEVER hardcode secrets)
- Allowlisted Origins: ${originsText}
- Signed Customer Tokens: ${ctx.requireSignedTokens ? "REQUIRED (HMAC-SHA256)" : "DISABLED"}

### Implementation Steps
1. **Locate Existing Cancel Button:**
   - Find the billing page component containing our existing "Cancel Subscription" trigger button and assign a stable selector (e.g. \`id="cancel-subscription-btn"\` or \`data-testid="cancel-subscription-btn"\`) for \`cancelSelector\`.

${hmacSection}

3. **Mount Embed in SPA Lifecycle (\`useEffect\`, NOT \`DOMContentLoaded\`):**
   - Load \`${ctx.scriptOrigin}/churn-rescue.min.js\` dynamically inside a client-side \`useEffect\` (or \`<Script>\` + \`onLoad\`), and immediately bind if \`window.ChurnRescue\` is already defined so Next.js/React route transitions always attach cleanly.
   - Fetch \`{ customerSignature, signatureExpiresAt }\` from our backend endpoint first, then call \`window.ChurnRescue.init({ apiKey, cancelSelector, stripeCustomerId, customerSignature, signatureExpiresAt, tier, subscriptionStatus, lastActive, monthlySpendUsd, modalOrigin: "${ctx.scriptOrigin}", onClose })\`.

4. **Strict Security Rules:**
   - NEVER place \`CHURN_RESCUE_SIGNING_SECRET\` (\`cr_sig_...\`) in client components, \`NEXT_PUBLIC_*\` env vars, or browser JS.
   - Verify our app origin matches the allowlist above before testing.`;
}

export function buildDeveloperHandoffMarkdown(
  ctx: InstallGuideContext
): string {
  const keyDisplay = ctx.apiKeyPrefix ? `${ctx.apiKeyPrefix}...` : "cr_live_...";
  const originsList =
    ctx.allowedOrigins.length > 0
      ? ctx.allowedOrigins.map((o) => `- \`${o}\``).join("\n")
      : "- _(No origins allowlisted yet — add in `/dashboard/install`)_";

  const nodeSnippet = buildNodeSigningSnippet();
  const pythonSnippet = buildPythonSigningSnippet();
  const nextSnippet = buildNextJsReactSnippet({
    scriptOrigin: ctx.scriptOrigin,
    apiKeyPrefix: ctx.apiKeyPrefix,
    requireSignedTokens: ctx.requireSignedTokens,
  });
  const htmlSnippet = buildEmbedInstallSnippet({
    scriptOrigin: ctx.scriptOrigin,
    apiKeyPrefix: ctx.apiKeyPrefix,
    requireSignedTokens: ctx.requireSignedTokens,
  });

  return `# Churn-Rescue Installation Guide — ${ctx.companyName}

> **Security Notice:** Plaintext credentials are intentionally omitted from this file. Obtain the full \`cr_live_...\` API key and \`cr_sig_...\` signing secret via your team's secrets manager (1Password, Vault, Vercel, or Railway env vars) — **never share \`cr_sig_...\` in Slack or email**.

## Environment Variables
- Frontend (public): \`NEXT_PUBLIC_CHURN_RESCUE_API_KEY\` (prefix: \`${keyDisplay}\`)
- Backend (server-only): \`CHURN_RESCUE_SIGNING_SECRET\` (\`cr_sig_...\`)

## Allowlisted Origins
${originsList}

## Step 1 · Backend HMAC Token Helper
Sign UTF-8 \`"{stripeCustomerId}:{signatureExpiresAt}"\` using lowercase HMAC-SHA256 hex (Unix epoch seconds, TTL <= 3600s).

### Node.js / TypeScript
\`\`\`ts
${nodeSnippet}
\`\`\`

### Python
\`\`\`python
${pythonSnippet}
\`\`\`

## Step 2 · Mount the 1.7 KB Embed Script

### Next.js / React (App Router Client Component)
\`\`\`tsx
${nextSnippet}
\`\`\`

### Plain HTML / Rails / Django
\`\`\`html
${htmlSnippet}
\`\`\`
`;
}

export function buildDeveloperSlackMessage(
  ctx: InstallGuideContext
): string {
  const keyDisplay = ctx.apiKeyPrefix ? `${ctx.apiKeyPrefix}...` : "cr_live_...";
  const origins =
    ctx.allowedOrigins.length > 0
      ? ctx.allowedOrigins.join(", ")
      : "not configured yet";

  return [
    `Hey! Can you wire up Churn-Rescue on our billing cancel button for *${ctx.companyName}*?`,
    `• Script URL: \`${ctx.scriptOrigin}/churn-rescue.min.js\``,
    `• Public API key prefix: \`${keyDisplay}\` (set \`NEXT_PUBLIC_CHURN_RESCUE_API_KEY\` from our password manager)`,
    `• Backend signing secret: set \`CHURN_RESCUE_SIGNING_SECRET\` via our secrets manager / vault (please do *not* ask for \`cr_sig_...\` in chat)`,
    `• Allowlisted origins: ${origins}`,
    `• Token spec: \`HMAC-SHA256(secret, "\${stripeCustomerId}:\${unixExpiresSeconds}")\` lowercase hex (15m TTL)`,
    `I've attached/exported \`churn-rescue-${sanitizeWorkspaceSlug(ctx.companyName)}-install-guide.md\` with the copy-paste Next.js & backend snippets.`,
  ].join("\n");
}

export function downloadDeveloperGuideMarkdown(
  ctx: InstallGuideContext
): string {
  const slug = sanitizeWorkspaceSlug(ctx.companyName);
  const filename = `churn-rescue-${slug}-install-guide.md`;
  const markdown = buildDeveloperHandoffMarkdown(ctx);
  const blob = new Blob([markdown], {
    type: "text/markdown;charset=utf-8",
  });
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
