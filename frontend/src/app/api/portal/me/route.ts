import { NextResponse } from "next/server";
import { proxyToFastApi } from "@/lib/portal-bff";

export async function GET(): Promise<NextResponse> {
  return proxyToFastApi("/api/auth/me", { method: "GET" });
}
