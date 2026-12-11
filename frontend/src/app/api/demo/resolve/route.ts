import { NextResponse } from "next/server";
import { z } from "zod";
import {
  DEMO_SUBSCRIPTION_ID,
  expireDemoSessionBestEffort,
  parseJsonBody,
  UUID_PATTERN,
} from "@/lib/demo-proxy";
import {
  ChurnIntentSchema,
  ResolveOutcome,
  SuggestedAction,
  SuggestedActionSchema,
} from "@/types/api";

const DemoResolveRequestSchema = z.object({
  session_id: z.string().regex(UUID_PATTERN),
  user_decision: z.enum(["ACCEPT", "DECLINE"]),
  selected_intent: ChurnIntentSchema.nullable().optional(),
  suggested_action: SuggestedActionSchema.nullable().optional(),
});

function clampNumber(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(Math.trunc(value), max));
}

function buildSimulatedResolution(
  userDecision: "ACCEPT" | "DECLINE",
  selectedIntent: z.infer<typeof ChurnIntentSchema> | null | undefined,
  suggestedAction: SuggestedAction | null | undefined
): {
  outcome: ResolveOutcome;
  stripeActionTaken: string;
  confirmationMessage: string;
  onboardingUrl?: string;
} {
  if (userDecision === "DECLINE" || selectedIntent === "PROCESS_CANCEL") {
    return {
      outcome: "CANCELLED",
      stripeActionTaken: "cancel_at_period_end",
      confirmationMessage:
        "Sandbox preview: your subscription is scheduled to cancel at the end of the current billing period. No live Stripe charge or mutation occurred.",
    };
  }

  switch (selectedIntent) {
    case "OFFER_PAUSE": {
      const months = clampNumber(
        suggestedAction?.pause_duration_months ?? 3,
        1,
        3
      );
      return {
        outcome: "PAUSED",
        stripeActionTaken: "pause_collection",
        confirmationMessage: `Sandbox preview: billing paused for ${months} month${
          months === 1 ? "" : "s"
        } ($0 billed while paused). No live Stripe mutation occurred.`,
      };
    }

    case "OFFER_DISCOUNT": {
      const percent = clampNumber(
        suggestedAction?.discount_percent ?? 20,
        5,
        30
      );
      const months = clampNumber(
        suggestedAction?.discount_duration_months ?? 3,
        1,
        3
      );
      return {
        outcome: "DISCOUNTED",
        stripeActionTaken: "apply_coupon",
        confirmationMessage: `Sandbox preview: ${percent}% discount applied for ${months} month${
          months === 1 ? "" : "s"
        }. No live Stripe mutation occurred.`,
      };
    }

    case "OFFER_DOWNSELL": {
      const planName =
        suggestedAction?.target_plan_name?.trim() || "Lite Plan";
      return {
        outcome: "DOWNGRADED",
        stripeActionTaken: "switch_price",
        confirmationMessage: `Sandbox preview: switched subscription item to ${planName} with zero proration. No live Stripe mutation occurred.`,
      };
    }

    case "OFFER_TRIAL_EXTENSION": {
      const days = clampNumber(
        suggestedAction?.trial_extension_days ?? 14,
        7,
        21
      );
      const onboardingUrl =
        suggestedAction?.onboarding_url?.trim() ||
        "https://cal.com/acme-analytics/onboarding";
      return {
        outcome: "TRIAL_EXTENDED",
        stripeActionTaken: "extend_trial",
        confirmationMessage: `Sandbox preview: extended trial by ${days} days with $0 billed during the extension. No live Stripe mutation occurred.`,
        onboardingUrl,
      };
    }

    default:
      return {
        outcome: "CANCELLED",
        stripeActionTaken: "cancel_at_period_end",
        confirmationMessage:
          "Sandbox preview: your subscription is scheduled to cancel at the end of the current billing period. No live Stripe mutation occurred.",
      };
  }
}

export async function POST(request: Request): Promise<NextResponse> {
  const rawBody = await parseJsonBody(request);
  const parsed = DemoResolveRequestSchema.safeParse(rawBody);
  if (!parsed.success) {
    return NextResponse.json(
      { detail: "Invalid payload for /api/demo/resolve." },
      { status: 400 }
    );
  }

  const { session_id, user_decision, selected_intent, suggested_action } =
    parsed.data;

  // Best-effort cleanup of the demo session on FastAPI (never calls FastAPI /resolve or Stripe)
  await expireDemoSessionBestEffort(session_id);

  const simulated = buildSimulatedResolution(
    user_decision,
    selected_intent,
    suggested_action
  );

  return NextResponse.json({
    session_id,
    outcome: simulated.outcome,
    stripe_action_taken: simulated.stripeActionTaken,
    stripe_subscription_id: DEMO_SUBSCRIPTION_ID,
    confirmation_message: simulated.confirmationMessage,
    ...(simulated.onboardingUrl
      ? { onboarding_url: simulated.onboardingUrl }
      : {}),
    session_status: "COMPLETED",
  });
}
