import { NextResponse } from "next/server";
import { parseJsonBody, proxyBackendPost } from "@/lib/demo-proxy";

export async function POST(request: Request): Promise<NextResponse> {
  const body = await parseJsonBody(request);
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return NextResponse.json(
      { detail: "Invalid JSON payload for /api/demo/start." },
      { status: 400 }
    );
  }

  return proxyBackendPost("/api/session/start", body);
}
