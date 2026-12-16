import { currentUser } from "@clerk/nextjs/server";
import { NextResponse } from "next/server";
import { parsePortalRequestJson, proxyToFastApi } from "@/lib/portal-bff";

export async function POST(request: Request): Promise<NextResponse> {
  const user = await currentUser();
  if (!user) {
    return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
  }

  const primaryEmail =
    user.emailAddresses.find((addr) => addr.id === user.primaryEmailAddressId)
      ?.emailAddress ?? user.emailAddresses[0]?.emailAddress;

  if (!primaryEmail) {
    return NextResponse.json(
      { detail: "Clerk user does not have a verified email address." },
      { status: 400 }
    );
  }

  const rawBody = await parsePortalRequestJson(request);
  if (!rawBody || typeof rawBody.company_name !== "string") {
    return NextResponse.json(
      { detail: "company_name is required." },
      { status: 400 }
    );
  }

  const fullName =
    [user.firstName, user.lastName].filter(Boolean).join(" ").trim() ||
    user.fullName?.trim() ||
    null;

  const allowedOrigin =
    typeof rawBody.allowed_origin === "string" && rawBody.allowed_origin.trim()
      ? rawBody.allowed_origin.trim()
      : null;

  const upstreamPayload = {
    company_name: rawBody.company_name,
    email: primaryEmail,
    ...(fullName ? { full_name: fullName } : {}),
    ...(allowedOrigin ? { allowed_origin: allowedOrigin } : {}),
  };

  return proxyToFastApi("/api/auth/workspace", {
    method: "POST",
    body: JSON.stringify(upstreamPayload),
  });
}
