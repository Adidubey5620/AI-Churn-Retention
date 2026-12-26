import { z } from "zod";
import {
  BackendErrorResponseSchema,
  DemoResolveRequest,
  ExpireResponse,
  ExpireResponseSchema,
  MessageResponse,
  MessageResponseSchema,
  ResolveRequest,
  ResolveResponse,
  ResolveResponseSchema,
  SessionStartRequest,
  SessionStartResponse,
  SessionStartResponseSchema,
  UserMessageRequest,
} from "@/types/api";

const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  if (configured && configured.length > 0) {
    return configured.replace(/\/+$/, "");
  }
  return DEFAULT_API_BASE_URL;
}

export class ApiError extends Error {
  public readonly statusCode: number;
  public readonly errorCode: string;
  public readonly detail: string;

  constructor(statusCode: number, errorCode: string, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.statusCode = statusCode;
    this.errorCode = errorCode;
    this.detail = detail;
  }

  public get isExpired(): boolean {
    return this.statusCode === 410;
  }

  public get isForbidden(): boolean {
    return this.statusCode === 403;
  }

  public get isRateLimited(): boolean {
    return this.statusCode === 429;
  }

  public get isConflict(): boolean {
    return this.statusCode === 409;
  }
}

function getFriendlyStatusMessage(statusCode: number, rawDetail: string): string {
  switch (statusCode) {
    case 400:
      return rawDetail || "Your request could not be processed.";
    case 401:
      return "Authentication failed. Please check your Churn-Rescue API key.";
    case 403:
      return "This origin is not authorized to use this Churn-Rescue API key.";
    case 404:
      return rawDetail || "No active session or subscription was found.";
    case 409:
      return rawDetail || "This cancellation session is no longer active.";
    case 410:
      return "Your session has expired due to inactivity.";
    case 429:
      return "Too many requests in a short time. Please wait a moment and try again.";
    case 502:
    case 503:
      return (
        rawDetail ||
        "We hit a temporary snag talking to our billing provider. Please try again."
      );
    default:
      return rawDetail || "An unexpected error occurred. Please try again.";
  }
}

async function fetchValidatedJson<TSchema extends z.ZodTypeAny>(
  url: string,
  schema: TSchema,
  headers: HeadersInit,
  init: RequestInit
): Promise<z.infer<TSchema>> {
  let response: Response;

  try {
    response = await fetch(url, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...headers,
        ...(init.headers ?? {}),
      },
    });
  } catch {
    throw new ApiError(
      0,
      "NetworkError",
      "Unable to reach the retention service. Check your connection and try again."
    );
  }

  let parsedBody: unknown = null;
  try {
    parsedBody = await response.json();
  } catch {
    parsedBody = null;
  }

  if (!response.ok) {
    const errParsed = BackendErrorResponseSchema.safeParse(parsedBody);
    const errorCode = errParsed.success ? errParsed.data.error : "HTTP Error";
    let rawDetail = errParsed.success ? errParsed.data.detail : "";
    if (
      !rawDetail &&
      typeof parsedBody === "object" &&
      parsedBody !== null &&
      "detail" in parsedBody &&
      typeof (parsedBody as { detail: unknown }).detail === "string"
    ) {
      rawDetail = (parsedBody as { detail: string }).detail;
    }
    throw new ApiError(
      response.status,
      errorCode,
      getFriendlyStatusMessage(response.status, rawDetail.trim())
    );
  }

  const validated = schema.safeParse(parsedBody);
  if (!validated.success) {
    throw new ApiError(
      500,
      "SchemaValidationError",
      "Received an unexpected response format from the server."
    );
  }

  return validated.data;
}

async function requestJson<TSchema extends z.ZodTypeAny>(
  path: string,
  apiKey: string,
  schema: TSchema,
  init: RequestInit
): Promise<z.infer<TSchema>> {
  return fetchValidatedJson(
    `${getApiBaseUrl()}${path}`,
    schema,
    { "X-Api-Key": apiKey },
    init
  );
}

async function requestDemoJson<TSchema extends z.ZodTypeAny>(
  path: string,
  schema: TSchema,
  init: RequestInit
): Promise<z.infer<TSchema>> {
  return fetchValidatedJson(path, schema, {}, init);
}

// ---------------------------------------------------------------------------
// Direct Backend Client (Embed / Host Modal with Tenant X-Api-Key)
// ---------------------------------------------------------------------------
export async function startSession(
  apiKey: string,
  payload: SessionStartRequest
): Promise<SessionStartResponse> {
  return requestJson(
    "/api/session/start",
    apiKey,
    SessionStartResponseSchema,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function sendMessage(
  apiKey: string,
  sessionId: string,
  payload: UserMessageRequest
): Promise<MessageResponse> {
  return requestJson(
    `/api/session/${encodeURIComponent(sessionId)}/message`,
    apiKey,
    MessageResponseSchema,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function resolveSession(
  apiKey: string,
  sessionId: string,
  payload: ResolveRequest
): Promise<ResolveResponse> {
  const bodyPayload: ResolveRequest =
    payload.selected_intent !== undefined
      ? {
          user_decision: payload.user_decision,
          selected_intent: payload.selected_intent,
        }
      : { user_decision: payload.user_decision };

  return requestJson(
    `/api/session/${encodeURIComponent(sessionId)}/resolve`,
    apiKey,
    ResolveResponseSchema,
    {
      method: "POST",
      body: JSON.stringify(bodyPayload),
    }
  );
}

export async function expireSession(
  apiKey: string,
  sessionId: string
): Promise<ExpireResponse> {
  return requestJson(
    `/api/session/${encodeURIComponent(sessionId)}/expire`,
    apiKey,
    ExpireResponseSchema,
    {
      method: "POST",
      keepalive: true,
    }
  );
}

// ---------------------------------------------------------------------------
// Public Homepage Playground Client (Proxied via Next.js /api/demo/*)
// ---------------------------------------------------------------------------
export async function startDemoSession(
  payload: SessionStartRequest
): Promise<SessionStartResponse> {
  return requestDemoJson("/api/demo/start", SessionStartResponseSchema, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function sendDemoMessage(
  sessionId: string,
  payload: UserMessageRequest
): Promise<MessageResponse> {
  return requestDemoJson("/api/demo/message", MessageResponseSchema, {
    method: "POST",
    body: JSON.stringify({
      session_id: sessionId,
      user_message: payload.user_message,
    }),
  });
}

export async function resolveDemoSession(
  sessionId: string,
  payload: DemoResolveRequest
): Promise<ResolveResponse> {
  const bodyPayload: {
    session_id: string;
    user_decision: DemoResolveRequest["user_decision"];
    selected_intent?: DemoResolveRequest["selected_intent"];
    suggested_action?: DemoResolveRequest["suggested_action"];
  } = {
    session_id: sessionId,
    user_decision: payload.user_decision,
    ...(payload.selected_intent !== undefined
      ? { selected_intent: payload.selected_intent }
      : {}),
    ...(payload.suggested_action !== undefined
      ? { suggested_action: payload.suggested_action }
      : {}),
  };

  return requestDemoJson("/api/demo/resolve", ResolveResponseSchema, {
    method: "POST",
    body: JSON.stringify(bodyPayload),
  });
}

export async function expireDemoSession(
  sessionId: string
): Promise<ExpireResponse> {
  return requestDemoJson("/api/demo/expire", ExpireResponseSchema, {
    method: "POST",
    keepalive: true,
    body: JSON.stringify({ session_id: sessionId }),
  });
}
