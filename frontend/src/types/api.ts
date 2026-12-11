import { z } from "zod";

// ---------------------------------------------------------------------------
// Intent & Session Enums (1-to-1 with backend/app/schemas/)
// ---------------------------------------------------------------------------
export type ChurnIntent =
  | "OFFER_PAUSE"
  | "OFFER_DISCOUNT"
  | "OFFER_DOWNSELL"
  | "OFFER_TRIAL_EXTENSION"
  | "PROCESS_CANCEL";

export const ChurnIntentSchema = z.enum([
  "OFFER_PAUSE",
  "OFFER_DISCOUNT",
  "OFFER_DOWNSELL",
  "OFFER_TRIAL_EXTENSION",
  "PROCESS_CANCEL",
]);

export type MessageSessionStatus =
  | "ACTIVE"
  | "PENDING_USER_DECISION"
  | "COMPLETED"
  | "EXPIRED";

export type ResolveSessionStatus = "COMPLETED" | "STRIPE_ERROR";

export type ExpireSessionStatus = "EXPIRED" | "COMPLETED" | "STRIPE_ERROR";

export type ResolveOutcome =
  | "PAUSED"
  | "DISCOUNTED"
  | "DOWNGRADED"
  | "TRIAL_EXTENDED"
  | "CANCELLED";

export type UserDecision = "ACCEPT" | "DECLINE";

// ---------------------------------------------------------------------------
// Request Payloads (1-to-1 with backend/app/schemas/session.py)
// ---------------------------------------------------------------------------
export interface SessionStartRequest {
  stripe_customer_id: string;
  subscription_tier: string;
  subscription_status?: string | null | undefined;
  last_active_date: string;
  monthly_spend_usd: number;
  custom_context?: Record<string, string> | null | undefined;
}

export interface UserMessageRequest {
  user_message: string;
}

export interface ResolveRequest {
  user_decision: UserDecision;
  selected_intent?: ChurnIntent;
}

// ---------------------------------------------------------------------------
// Response Payloads + Runtime Zod Validation
// ---------------------------------------------------------------------------
export const SessionStartResponseSchema = z.object({
  session_id: z.string().uuid(),
  ai_message: z.string(),
  session_status: z.literal("ACTIVE"),
  exchange_count: z.number().int(),
  max_exchanges: z.number().int(),
});

export type SessionStartResponse = z.infer<typeof SessionStartResponseSchema>;

export const SuggestedActionSchema = z.object({
  type: z.enum(["pause", "discount", "downsell", "trial_extension", "cancel"]),
  pause_duration_months: z.number().int().min(1).max(3).nullable().optional(),
  discount_percent: z.number().int().min(5).max(50).nullable().optional(),
  discount_duration_months: z
    .number()
    .int()
    .min(1)
    .max(6)
    .nullable()
    .optional(),
  target_plan_name: z.string().max(100).nullable().optional(),
  target_plan_price_usd: z.number().min(0).nullable().optional(),
  trial_extension_days: z.number().int().min(7).max(30).nullable().optional(),
  onboarding_url: z.string().max(500).nullable().optional(),
});

export type SuggestedAction = z.infer<typeof SuggestedActionSchema>;

export const AlternativeOfferSchema = z.object({
  intent: ChurnIntentSchema,
  suggested_action: SuggestedActionSchema,
});

export type AlternativeOffer = z.infer<typeof AlternativeOfferSchema>;

export const IntentClassificationSchema = z.object({
  intent: ChurnIntentSchema,
  confidence: z.number().min(0).max(1),
  churn_reason_summary: z.string(),
  suggested_action: SuggestedActionSchema,
  alternative_offer: AlternativeOfferSchema.nullable().optional(),
});

export type IntentClassification = z.infer<typeof IntentClassificationSchema>;

export const MessageResponseSchema = z.object({
  session_id: z.string().uuid(),
  ai_message: z.string(),
  intent_classified: z.boolean(),
  classification: IntentClassificationSchema.nullable().optional(),
  session_status: z.enum([
    "ACTIVE",
    "PENDING_USER_DECISION",
    "COMPLETED",
    "EXPIRED",
  ]),
  exchange_count: z.number().int(),
});

export type MessageResponse = z.infer<typeof MessageResponseSchema>;

export const ResolveResponseSchema = z.object({
  session_id: z.string().uuid(),
  outcome: z.enum([
    "PAUSED",
    "DISCOUNTED",
    "DOWNGRADED",
    "TRIAL_EXTENDED",
    "CANCELLED",
  ]),
  stripe_action_taken: z.string(),
  stripe_subscription_id: z.string().regex(/^sub_[a-zA-Z0-9]+$/),
  confirmation_message: z.string(),
  onboarding_url: z.string().nullable().optional(),
  session_status: z.enum(["COMPLETED", "STRIPE_ERROR"]),
});

export type ResolveResponse = z.infer<typeof ResolveResponseSchema>;

export const ExpireResponseSchema = z.object({
  session_id: z.string().uuid(),
  session_status: z.enum(["EXPIRED", "COMPLETED", "STRIPE_ERROR"]),
});

export type ExpireResponse = z.infer<typeof ExpireResponseSchema>;

export const BackendErrorResponseSchema = z.object({
  error: z.string(),
  detail: z.string(),
  status_code: z.number().int(),
});

export type BackendErrorResponse = z.infer<typeof BackendErrorResponseSchema>;

// ---------------------------------------------------------------------------
// Iframe <-> Host Snippet postMessage Trust-Boundary Schemas
// ---------------------------------------------------------------------------
export const ChurnRescueTelemetrySchema = z.object({
  apiKey: z.string().min(1),
  stripeCustomerId: z.string().regex(/^cus_[a-zA-Z0-9]+$/),
  tier: z.string().min(1),
  subscriptionStatus: z.string().min(1).max(30).nullable().optional(),
  lastActive: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
  monthlySpendUsd: z.number().min(0).max(100000),
  customContext: z.record(z.string(), z.string()).optional(),
});

export type ChurnRescueTelemetry = z.infer<typeof ChurnRescueTelemetrySchema>;

export const ParentToEmbedMessageSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("CHURN_RESCUE_INIT"),
    payload: ChurnRescueTelemetrySchema,
  }),
  z.object({
    type: z.literal("CHURN_RESCUE_PARENT_DISMISS"),
  }),
]);

export type ParentToEmbedMessage = z.infer<typeof ParentToEmbedMessageSchema>;

export type EmbedCloseReason = "user_dismissed" | "completed" | "expired";

export interface EmbedToParentMessage {
  type: "CHURN_RESCUE_READY" | "CHURN_RESCUE_CLOSE";
  reason?: EmbedCloseReason | undefined;
  outcome?: ResolveOutcome | undefined;
  sessionId?: string | undefined;
}

// ---------------------------------------------------------------------------
// Public Homepage Playground Types
// ---------------------------------------------------------------------------
export type ChurnModalTransport = "embed" | "playground";

export interface DemoResolveRequest {
  user_decision: UserDecision;
  selected_intent?: ChurnIntent;
  suggested_action?: SuggestedAction | null | undefined;
}

export type PlaygroundLifecycleEvent =
  | {
      type: "TURN_1_RENDERED";
      openingMessage: string;
      latencyMs: 0;
    }
  | {
      type: "SESSION_STARTED";
      sessionId: string;
      latencyMs: number;
    }
  | {
      type: "MESSAGE_SENT";
      userMessage: string;
    }
  | {
      type: "MESSAGE_RECEIVED";
      intentClassified: boolean;
      classification: IntentClassification | null;
      exchangeCount: number;
      latencyMs: number;
    }
  | {
      type: "OFFER_RESOLVED";
      decision: UserDecision;
      selectedIntent: ChurnIntent;
      resolveResponse: ResolveResponse;
      stripeSnippet: string;
      latencyMs: number;
    }
  | {
      type: "SESSION_ERROR";
      message: string;
    };
