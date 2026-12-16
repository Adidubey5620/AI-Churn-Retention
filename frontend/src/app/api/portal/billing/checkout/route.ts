import { NextResponse } from "next/server";
import { proxyToFastApi } from "@/lib/portal-bff";

export async function POST(): Promise<NextResponse> {
  return proxyToFastApi("/api/portal/billing/checkout", { method: "POST" });
}
