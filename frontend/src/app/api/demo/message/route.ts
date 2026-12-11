import { NextResponse } from "next/server";
import { z } from "zod";
import {
  parseJsonBody,
  proxyBackendPost,
  UUID_PATTERN,
} from "@/lib/demo-proxy";

const DemoMessageRequestSchema = z.object({
  session_id: z.string().regex(UUID_PATTERN),
  user_message: z.string().min(1).max(2000),
});

export async function POST(request: Request): Promise<NextResponse> {
  const rawBody = await parseJsonBody(request);
  const parsed = DemoMessageRequestSchema.safeParse(rawBody);
  if (!parsed.success) {
    return NextResponse.json(
      { detail: "Invalid session_id or user_message." },
      { status: 400 }
    );
  }

  return proxyBackendPost(
    `/api/session/${encodeURIComponent(parsed.data.session_id)}/message`,
    { user_message: parsed.data.user_message }
  );
}
