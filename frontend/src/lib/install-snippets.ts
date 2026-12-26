export const MAX_ALLOWED_ORIGINS = 20;

export interface NormalizedOriginResult {
  origin: string | null;
  error: string | null;
}

export function normalizeAndValidateOrigin(raw: string): NormalizedOriginResult {
  const cleaned = raw.trim();
  if (!cleaned) {
    return { origin: null, error: "Enter an origin URL such as https://app.yourcompany.com." };
  }
  if (cleaned.includes("*")) {
    return { origin: null, error: "Wildcard '*' origins are not allowed." };
  }
  if (/\s/.test(cleaned)) {
    return { origin: null, error: "Origin must not contain whitespace." };
  }

  let parsed: URL;
  try {
    parsed = new URL(cleaned);
  } catch {
    return {
      origin: null,
      error: "Enter a valid origin URL starting with http:// or https://.",
    };
  }

  const scheme = parsed.protocol.toLowerCase();
  if (scheme !== "http:" && scheme !== "https:") {
    return {
      origin: null,
      error: "Origin must use http:// or https://.",
    };
  }
  if (parsed.username || parsed.password) {
    return {
      origin: null,
      error: "Origin must not include username or password credentials.",
    };
  }
  if (!parsed.hostname) {
    return {
      origin: null,
      error: "Origin must include a valid hostname.",
    };
  }
  if (parsed.pathname !== "/" || parsed.search || parsed.hash) {
    return {
      origin: null,
      error: "Origin must not include a path, query string, or hash.",
    };
  }

  return {
    origin: `${scheme}//${parsed.host.toLowerCase()}`,
    error: null,
  };
}

export function buildNodeSigningSnippet(): string {
  return `import crypto from "node:crypto";

export function createChurnRescueSignature(stripeCustomerId: string) {
  const signingSecret = process.env.CHURN_RESCUE_SIGNING_SECRET;
  if (!signingSecret) {
    throw new Error("Missing CHURN_RESCUE_SIGNING_SECRET");
  }

  // Unix epoch seconds (must stay within backend max TTL of 3600s)
  const signatureExpiresAt = Math.floor(Date.now() / 1000) + 900;
  const message = \`\${stripeCustomerId}:\${signatureExpiresAt}\`;
  const customerSignature = crypto
    .createHmac("sha256", signingSecret)
    .update(message, "utf8")
    .digest("hex");

  return { customerSignature, signatureExpiresAt };
}`;
}

export function buildPythonSigningSnippet(): string {
  return `import hashlib
import hmac
import os
import time


def create_churn_rescue_signature(stripe_customer_id: str) -> dict[str, str | int]:
    signing_secret = os.environ["CHURN_RESCUE_SIGNING_SECRET"]
    # Unix epoch seconds (must stay within backend max TTL of 3600s)
    signature_expires_at = int(time.time()) + 900
    message = f"{stripe_customer_id}:{signature_expires_at}".encode("utf-8")
    customer_signature = hmac.new(
        signing_secret.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()
    return {
        "customerSignature": customer_signature,
        "signatureExpiresAt": signature_expires_at,
    }`;
}

export function buildEmbedInstallSnippet(options: {
  scriptOrigin: string;
  apiKeyPrefix: string | null;
  requireSignedTokens: boolean;
}): string {
  const keyPlaceholder = options.apiKeyPrefix
    ? `${options.apiKeyPrefix}...`
    : "cr_live_...";

  const signedLines = options.requireSignedTokens
    ? `      customerSignature: "<hmac_sha256_hex_from_step_1>",
      signatureExpiresAt: 1767225600,\n`
    : `      // Signed customer tokens are disabled for this workspace.\n`;

  return `<script src="${options.scriptOrigin}/churn-rescue.min.js" defer></script>
<script>
  window.addEventListener("DOMContentLoaded", function () {
    window.ChurnRescue.init({
      apiKey: "${keyPlaceholder}", // Paste full cr_live_... key from reveal
      cancelSelector: "#cancel-subscription-btn",
      stripeCustomerId: "cus_...",
${signedLines}      tier: "team",
      subscriptionStatus: "active",
      lastActive: "2026-12-01",
      monthlySpendUsd: 149,
      modalOrigin: "${options.scriptOrigin}",
      onClose: function (detail) {
        if (detail && detail.outcome) {
          console.log("Retention outcome:", detail.outcome, detail.sessionId);
        }
      }
    });
  });
</script>`;
}

export function buildNextJsReactSnippet(options: {
  scriptOrigin: string;
  apiKeyPrefix: string | null;
  requireSignedTokens: boolean;
}): string {
  const keyHint = options.apiKeyPrefix
    ? `${options.apiKeyPrefix}...`
    : "cr_live_...";

  const tokenFetchBlock = options.requireSignedTokens
    ? `      // Step 1 bridge: mint short-lived HMAC token on your backend
      const tokenRes = await fetch("/api/billing/churn-token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stripeCustomerId }),
      });
      if (!tokenRes.ok || cancelled) return;
      const { customerSignature, signatureExpiresAt } = await tokenRes.json();

`
    : "";

  const signedInitLines = options.requireSignedTokens
    ? `        customerSignature,
        signatureExpiresAt,\n`
    : "";

  return `"use client";

import { useEffect } from "react";

interface ChurnRescueButtonMountProps {
  stripeCustomerId: string;
  tier: string;
  lastActive: string;
  monthlySpendUsd: number;
}

export function ChurnRescueMount({
  stripeCustomerId,
  tier,
  lastActive,
  monthlySpendUsd,
}: ChurnRescueButtonMountProps) {
  useEffect(() => {
    let cancelled = false;

    async function bindEmbed() {
      if (!window.ChurnRescue || cancelled) return;
${tokenFetchBlock}      window.ChurnRescue.init({
        apiKey: process.env.NEXT_PUBLIC_CHURN_RESCUE_API_KEY ?? "${keyHint}",
        cancelSelector: "#cancel-subscription-btn",
        stripeCustomerId,
${signedInitLines}        tier,
        subscriptionStatus: "active",
        lastActive,
        monthlySpendUsd,
        modalOrigin: "${options.scriptOrigin}",
        onClose: (detail) => {
          if (detail?.outcome) {
            console.log("Retention outcome:", detail.outcome, detail.sessionId);
          }
        },
      });
    }

    if (window.ChurnRescue) {
      void bindEmbed();
    } else {
      const existing = document.querySelector<HTMLScriptElement>(
        'script[data-churn-rescue="true"]'
      );
      const script = existing ?? document.createElement("script");
      if (!existing) {
        script.src = "${options.scriptOrigin}/churn-rescue.min.js";
        script.defer = true;
        script.dataset.churnRescue = "true";
        document.body.appendChild(script);
      }
      const onLoad = () => void bindEmbed();
      script.addEventListener("load", onLoad, { once: true });
      return () => {
        cancelled = true;
        script.removeEventListener("load", onLoad);
      };
    }

    return () => {
      cancelled = true;
    };
  }, [stripeCustomerId, tier, lastActive, monthlySpendUsd]);

  return null;
}`;
}
