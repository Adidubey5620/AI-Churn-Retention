import { NextResponse } from "next/server";

const DEFAULT_BACKEND_API_URL = "http://127.0.0.1:8000";
const DEFAULT_DEMO_ALLOWED_ORIGIN = "http://localhost:3000";

export const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const DEMO_SUBSCRIPTION_ID = "sub_demo1234567890";

interface DemoEnvConfig {
  backendApiUrl: string;
  apiKey: string;
  allowedOrigin: string;
}

function readDemoEnvConfig(): DemoEnvConfig {
  const backendApiUrl =
    process.env.BACKEND_API_URL?.trim().replace(/\/+$/, "") ||
    DEFAULT_BACKEND_API_URL;
  const apiKey = process.env.DEMO_TENANT_API_KEY?.trim() || "";
  const vercelOrigin = process.env.VERCEL_URL?.trim()
    ? `https://${process.env.VERCEL_URL.trim().replace(/^https?:\/\//, "").replace(/\/+$/, "")}`
    : "";
  const allowedOrigin = (
    process.env.DEMO_ALLOWED_ORIGIN?.trim() ||
    process.env.NEXT_PUBLIC_APP_URL?.trim() ||
    vercelOrigin ||
    DEFAULT_DEMO_ALLOWED_ORIGIN
  ).replace(/\/+$/, "");
  return { backendApiUrl, apiKey, allowedOrigin };
}

export function isValidUuid(value: unknown): value is string {
  return typeof value === "string" && UUID_PATTERN.test(value);
}

export async function parseJsonBody(request: Request): Promise<unknown | null> {
  try {
    return await request.json();
  } catch {
    return null;
  }
}

export async function proxyBackendPost(
  path: string,
  body?: unknown
): Promise<NextResponse> {
  const { backendApiUrl, apiKey, allowedOrigin } = readDemoEnvConfig();

  if (!apiKey) {
    return NextResponse.json(
      {
        detail:
          "Demo playground is not configured (missing DEMO_TENANT_API_KEY).",
      },
      { status: 503 }
    );
  }

  let upstreamRes: Response;
  try {
    upstreamRes = await fetch(`${backendApiUrl}${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Api-Key": apiKey,
        Origin: allowedOrigin,
      },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      {
        detail:
          "Unable to reach the Churn-Rescue FastAPI backend. Ensure it is running.",
      },
      { status: 502 }
    );
  }

  let parsedPayload: unknown = null;
  try {
    parsedPayload = await upstreamRes.json();
  } catch {
    parsedPayload = { detail: "Upstream returned an unreadable response." };
  }

  return NextResponse.json(parsedPayload, { status: upstreamRes.status });
}

export async function expireDemoSessionBestEffort(
  sessionId: string
): Promise<void> {
  const { backendApiUrl, apiKey, allowedOrigin } = readDemoEnvConfig();
  if (!apiKey || !isValidUuid(sessionId)) {
    return;
  }
  try {
    await fetch(
      `${backendApiUrl}/api/session/${encodeURIComponent(sessionId)}/expire`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Api-Key": apiKey,
          Origin: allowedOrigin,
        },
        cache: "no-store",
      }
    );
  } catch {
    // Best-effort cleanup so public demo sessions do not remain ACTIVE in Neon
  }
}
