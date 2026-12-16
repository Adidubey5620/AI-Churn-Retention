import { NextResponse } from "next/server";
import { proxyToFastApi } from "@/lib/portal-bff";

export async function GET(request: Request): Promise<NextResponse> {
  const { searchParams } = new URL(request.url);
  const limit = searchParams.get("limit")?.trim();
  const path = limit
    ? `/api/portal/ledger?limit=${encodeURIComponent(limit)}`
    : "/api/portal/ledger";

  return proxyToFastApi(path, { method: "GET" });
}
