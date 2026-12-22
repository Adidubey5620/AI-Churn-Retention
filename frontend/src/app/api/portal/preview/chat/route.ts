import { NextResponse } from "next/server";
import { parsePortalRequestJson, proxyToFastApi } from "@/lib/portal-bff";

export async function POST(request: Request): Promise<NextResponse> {
  const body = await parsePortalRequestJson(request);
  if (!body) {
    return NextResponse.json(
      { detail: "Invalid JSON payload for /api/portal/preview/chat." },
      { status: 400 }
    );
  }

  return proxyToFastApi("/api/portal/preview/chat", {
    method: "POST",
    body: JSON.stringify(body),
  });
}
