import { auth } from "@clerk/nextjs/server";
import { NextResponse } from "next/server";

const DEFAULT_BACKEND_API_URL = "http://127.0.0.1:8000";

function getBackendApiUrl(): string {
  return (
    process.env.BACKEND_API_URL?.trim().replace(/\/+$/, "") ||
    DEFAULT_BACKEND_API_URL
  );
}

export async function parsePortalRequestJson(
  request: Request
): Promise<Record<string, unknown> | null> {
  try {
    const parsed: unknown = await request.json();
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      return null;
    }
    return parsed as Record<string, unknown>;
  } catch {
    return null;
  }
}

export async function proxyToFastApi(
  path: string,
  init?: RequestInit
): Promise<NextResponse> {
  const { userId, getToken } = await auth();
  if (!userId) {
    return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
  }

  const token = await getToken();
  if (!token) {
    return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
  }

  const headers = new Headers(init?.headers);
  headers.set("Authorization", `Bearer ${token}`);
  headers.set("Accept", "application/json");
  if (init?.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let upstreamRes: Response;
  try {
    upstreamRes = await fetch(`${getBackendApiUrl()}${path}`, {
      ...init,
      headers,
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      { detail: "Unable to reach the Churn-Rescue FastAPI backend." },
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
