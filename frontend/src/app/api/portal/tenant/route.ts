import { NextResponse } from "next/server";
import { parsePortalRequestJson, proxyToFastApi } from "@/lib/portal-bff";

export async function GET(): Promise<NextResponse> {
  return proxyToFastApi("/api/portal/tenant", { method: "GET" });
}

export async function PATCH(request: Request): Promise<NextResponse> {
  const body = await parsePortalRequestJson(request);
  if (!body) {
    return NextResponse.json(
      { detail: "Invalid JSON payload for /api/portal/tenant." },
      { status: 400 }
    );
  }

  return proxyToFastApi("/api/portal/tenant", {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}
