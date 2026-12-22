import { NextResponse } from "next/server";
import { parsePortalRequestJson, proxyToFastApi } from "@/lib/portal-bff";

export async function POST(request: Request): Promise<NextResponse> {
  const body = await parsePortalRequestJson(request);
  return proxyToFastApi("/api/portal/preview/start", {
    method: "POST",
    body: JSON.stringify(body ?? {}),
  });
}
