import { z } from "zod";
import type {
  PortalOfferPolicyUpdatePayload,
  PortalTenantResponse,
  RetentionOfferIntent,
} from "./portal-types";

export const RETENTION_INTENT_OPTIONS: readonly RetentionOfferIntent[] = [
  "OFFER_PAUSE",
  "OFFER_DISCOUNT",
  "OFFER_DOWNSELL",
  "OFFER_TRIAL_EXTENSION",
];

export interface OfferPolicyFormState {
  allowed_intents: RetentionOfferIntent[];
  allow_alternative_offer: boolean;
  pause_max_months: number;
  discount_max_percent: number;
  discount_max_months: number;
  trial_min_days: number;
  trial_max_days: number;
  lite_price_id: string;
  lite_plan_name: string;
  lite_plan_price_usd: string;
  onboarding_url: string;
}

const STRIPE_PRICE_ID_REGEX = /^price_[a-zA-Z0-9]+$/;

function parseNullableNumberString(raw: string): number | null | "INVALID" {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  const num = Number(trimmed);
  if (!Number.isFinite(num)) {
    return "INVALID";
  }
  return num;
}

function isValidHttpUrl(raw: string): boolean {
  if (/\s/.test(raw)) {
    return false;
  }
  try {
    const parsed = new URL(raw);
    return (
      (parsed.protocol === "http:" || parsed.protocol === "https:") &&
      Boolean(parsed.hostname)
    );
  } catch {
    return false;
  }
}

export const OfferPolicyPayloadSchema = z.object({
  lite_price_id: z
    .string()
    .max(255, "Stripe Lite Price ID must be 255 characters or fewer.")
    .regex(
      STRIPE_PRICE_ID_REGEX,
      "Stripe Lite Price ID must start with price_ followed by alphanumeric characters."
    )
    .nullable(),
  lite_plan_name: z
    .string()
    .max(100, "Lite Plan Name must be 100 characters or fewer.")
    .nullable(),
  lite_plan_price_usd: z
    .number()
    .finite("Lite Plan Price must be a valid number.")
    .min(0, "Lite Plan Price cannot be negative.")
    .max(100000, "Lite Plan Price cannot exceed $100,000.")
    .nullable(),
  onboarding_url: z
    .string()
    .max(500, "Onboarding URL must be 500 characters or fewer.")
    .refine(
      isValidHttpUrl,
      "Onboarding URL must be an http:// or https:// URL without spaces."
    )
    .nullable(),
  max_trial_extension_days: z.number().int().min(7).max(30).optional(),
  offer_policy: z.object({
    allowed_intents: z.array(
      z.enum([
        "OFFER_PAUSE",
        "OFFER_DISCOUNT",
        "OFFER_DOWNSELL",
        "OFFER_TRIAL_EXTENSION",
      ])
    ),
    allow_alternative_offer: z.boolean(),
    pause: z.object({
      max_months: z
        .number()
        .int("Pause max months must be a whole number.")
        .min(0, "Pause max months must be between 0 and 3.")
        .max(3, "Pause max months cannot exceed 3."),
    }),
    discount: z.object({
      max_percent: z
        .number()
        .int("Discount max percentage must be a whole number.")
        .min(0, "Discount percentage must be 0 or between 5 and 50.")
        .max(50, "Discount percentage cannot exceed 50%.")
        .refine(
          (val) => val === 0 || (val >= 5 && val <= 50),
          "Discount max percentage must be 0% (disabled) or between 5% and 50%."
        ),
      max_months: z
        .number()
        .int("Discount max months must be a whole number.")
        .min(0, "Discount max months must be between 0 and 6.")
        .max(6, "Discount max months cannot exceed 6."),
    }),
    trial_extension: z
      .object({
        min_days: z
          .number()
          .int("Trial min days must be a whole number.")
          .min(7, "Trial min days must be at least 7.")
          .max(30, "Trial min days cannot exceed 30."),
        max_days: z
          .number()
          .int("Trial max days must be a whole number.")
          .min(0, "Trial max days must be 0 or between 7 and 30.")
          .max(30, "Trial max days cannot exceed 30."),
      })
      .refine(
        (te) => te.max_days === 0 || te.max_days >= te.min_days,
        "Trial max days must be 0 (disabled) or greater than or equal to min days."
      ),
  }),
});

export function formStateFromTenant(
  tenant: PortalTenantResponse
): OfferPolicyFormState {
  const rawIntents = tenant.offer_policy.allowed_intents;
  const normalizedIntents: RetentionOfferIntent[] = [];
  for (const intent of RETENTION_INTENT_OPTIONS) {
    if (rawIntents.includes(intent)) {
      normalizedIntents.push(intent);
    }
  }

  return {
    allowed_intents: normalizedIntents,
    allow_alternative_offer: tenant.offer_policy.allow_alternative_offer,
    pause_max_months: tenant.offer_policy.pause.max_months,
    discount_max_percent: tenant.offer_policy.discount.max_percent,
    discount_max_months: tenant.offer_policy.discount.max_months,
    trial_min_days: tenant.offer_policy.trial_extension.min_days,
    trial_max_days: tenant.offer_policy.trial_extension.max_days,
    lite_price_id: tenant.lite_price_id ?? "",
    lite_plan_name: tenant.lite_plan_name ?? "",
    lite_plan_price_usd:
      tenant.lite_plan_price_usd !== null
        ? String(tenant.lite_plan_price_usd)
        : "",
    onboarding_url: tenant.onboarding_url ?? "",
  };
}

export function serializeOfferPolicyForm(form: OfferPolicyFormState): string {
  const orderedIntents = RETENTION_INTENT_OPTIONS.filter((intent) =>
    form.allowed_intents.includes(intent)
  );
  return JSON.stringify({
    allowed_intents: orderedIntents,
    allow_alternative_offer: form.allow_alternative_offer,
    pause_max_months: form.pause_max_months,
    discount_max_percent: form.discount_max_percent,
    discount_max_months: form.discount_max_months,
    trial_min_days: form.trial_min_days,
    trial_max_days: form.trial_max_days,
    lite_price_id: form.lite_price_id.trim(),
    lite_plan_name: form.lite_plan_name.trim(),
    lite_plan_price_usd: form.lite_plan_price_usd.trim(),
    onboarding_url: form.onboarding_url.trim(),
  });
}

export interface PolicyValidationResult {
  success: boolean;
  payload: PortalOfferPolicyUpdatePayload | null;
  fieldErrors: Record<string, string>;
  summaryError: string | null;
}

export function validateAndBuildPolicyPayload(
  form: OfferPolicyFormState
): PolicyValidationResult {
  const parsedPriceUsd = parseNullableNumberString(form.lite_plan_price_usd);
  if (parsedPriceUsd === "INVALID") {
    return {
      success: false,
      payload: null,
      fieldErrors: {
        lite_plan_price_usd: "Lite Plan Price must be a valid USD number.",
      },
      summaryError: "Lite Plan Price must be a valid USD number.",
    };
  }

  const trimmedLitePriceId = form.lite_price_id.trim();
  const trimmedLiteName = form.lite_plan_name.trim();
  const trimmedOnboardingUrl = form.onboarding_url.trim();
  const orderedIntents = RETENTION_INTENT_OPTIONS.filter((intent) =>
    form.allowed_intents.includes(intent)
  );

  const candidatePayload: PortalOfferPolicyUpdatePayload = {
    lite_price_id: trimmedLitePriceId || null,
    lite_plan_name: trimmedLiteName || null,
    lite_plan_price_usd: parsedPriceUsd,
    onboarding_url: trimmedOnboardingUrl || null,
    ...(form.trial_max_days >= 7
      ? { max_trial_extension_days: form.trial_max_days }
      : {}),
    offer_policy: {
      allowed_intents: orderedIntents,
      allow_alternative_offer: form.allow_alternative_offer,
      pause: {
        max_months: form.pause_max_months,
      },
      discount: {
        max_percent: form.discount_max_percent,
        max_months: form.discount_max_months,
      },
      trial_extension: {
        min_days: form.trial_min_days,
        max_days: form.trial_max_days,
      },
    },
  };

  const result = OfferPolicyPayloadSchema.safeParse(candidatePayload);
  if (!result.success) {
    const fieldErrors: Record<string, string> = {};
    for (const issue of result.error.issues) {
      const pathKey = issue.path.join(".");
      if (pathKey && !fieldErrors[pathKey]) {
        fieldErrors[pathKey] = issue.message;
      }
    }
    const firstMessage =
      result.error.issues[0]?.message ?? "Please review invalid policy fields.";
    return {
      success: false,
      payload: null,
      fieldErrors,
      summaryError: firstMessage,
    };
  }

  return {
    success: true,
    payload: candidatePayload,
    fieldErrors: {},
    summaryError: null,
  };
}

export function getEffectiveActiveIntents(
  form: OfferPolicyFormState
): RetentionOfferIntent[] {
  const hasValidLitePrice = STRIPE_PRICE_ID_REGEX.test(
    form.lite_price_id.trim()
  );
  const active: RetentionOfferIntent[] = [];

  for (const intent of RETENTION_INTENT_OPTIONS) {
    if (!form.allowed_intents.includes(intent)) {
      continue;
    }
    if (intent === "OFFER_PAUSE" && form.pause_max_months <= 0) {
      continue;
    }
    if (
      intent === "OFFER_DISCOUNT" &&
      (form.discount_max_percent < 5 || form.discount_max_months <= 0)
    ) {
      continue;
    }
    if (intent === "OFFER_DOWNSELL" && !hasValidLitePrice) {
      continue;
    }
    if (
      intent === "OFFER_TRIAL_EXTENSION" &&
      (form.trial_max_days <= 0 || form.trial_max_days < form.trial_min_days)
    ) {
      continue;
    }
    active.push(intent);
  }

  return active;
}
