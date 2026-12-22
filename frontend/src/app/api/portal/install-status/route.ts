import { NextResponse } from "next/server";
import { proxyToFastApi } from "@/lib/portal-bff";

export async function GET(): Promise<NextResponse> {
  return proxyToFastApi("/api/portal/install-status", { method: "GET" });
}
