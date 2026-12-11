import { NextResponse } from "next/server";
import { z } from "zod";
import {
  parseJsonBody,
  proxyBackendPost,
  UUID_PATTERN,
} from "@/lib/demo-proxy";

const DemoExpireRequestSchema = z.object({
  session_id: z.string().regex(UUID_PATTERN),
});

export async function POST(request: Request): Promise<NextResponse> {
  const rawBody = await parseJsonBody(request);
  const parsed = DemoExpireRequestSchema.safeParse(rawBody);
  if (!parsed.success) {
    return NextResponse.json(
      { detail: "Invalid session_id UUID." },
      { status: 400 }
    );
  }

  return proxyBackendPost(
    `/api/session/${encodeURIComponent(parsed.data.session_id)}/expire`
  );
}
