import type { ChurnRescueTelemetry, SessionStartRequest } from "@/types/api";

export interface DemoPersona {
  id: string;
  title: string;
  tier: string;
  monthlySpendUsd: number;
  daysInactive: number;
  inactiveLabel: string;
  subscriptionStatus: "active" | "trialing";
  stripeCustomerId: string;
  customContext?: Record<string, string>;
  suggestedPrompt: string;
}

const MS_PER_DAY = 86_400_000;

export function utcIsoDaysAgo(days: number, referenceNowMs: number): string {
  const now = new Date(referenceNowMs);
  const utcTodayMs = Date.UTC(
    now.getUTCFullYear(),
    now.getUTCMonth(),
    now.getUTCDate()
  );
  return new Date(utcTodayMs - days * MS_PER_DAY).toISOString().slice(0, 10);
}

export const DEFAULT_DEMO_PERSONA: DemoPersona = {
  id: "finished-project",
  title: "Finished Project",
  tier: "Team Plan",
  monthlySpendUsd: 149,
  daysInactive: 21,
  inactiveLabel: "21d inactive",
  subscriptionStatus: "active",
  stripeCustomerId: "cus_DemoPlayground01",
  suggestedPrompt: "My project is finished so no need for now",
};

export const DEMO_PERSONAS: readonly DemoPersona[] = [
  DEFAULT_DEMO_PERSONA,
  {
    id: "wasted-tokens",
    title: "Wasted Tokens",
    tier: "Team Plan",
    monthlySpendUsd: 149,
    daysInactive: 18,
    inactiveLabel: "18d inactive",
    subscriptionStatus: "active",
    stripeCustomerId: "cus_DemoPlayground01",
    customContext: {
      usage_note: "Using 18% of monthly token quota",
      seats: "8",
    },
    suggestedPrompt: "Paying for unused tokens and seats",
  },
  {
    id: "price-objection",
    title: "Price Objection",
    tier: "Team Plan",
    monthlySpendUsd: 149,
    daysInactive: 0,
    inactiveLabel: "Active today",
    subscriptionStatus: "active",
    stripeCustomerId: "cus_DemoPlayground01",
    suggestedPrompt: "It's too expensive for our budget right now",
  },
  {
    id: "trial-setup-blocker",
    title: "Trial Setup Blocker",
    tier: "Team Plan",
    monthlySpendUsd: 149,
    daysInactive: 2,
    inactiveLabel: "Trialing",
    subscriptionStatus: "trialing",
    stripeCustomerId: "cus_DemoPlayground01",
    suggestedPrompt: "Haven't finished setting up yet",
  },
];

export function buildPersonaTelemetry(
  persona: DemoPersona,
  referenceNowMs: number
): ChurnRescueTelemetry {
  return {
    apiKey: "playground-server-proxy",
    stripeCustomerId: persona.stripeCustomerId,
    tier: persona.tier,
    subscriptionStatus: persona.subscriptionStatus,
    lastActive: utcIsoDaysAgo(persona.daysInactive, referenceNowMs),
    monthlySpendUsd: persona.monthlySpendUsd,
    ...(persona.customContext ? { customContext: persona.customContext } : {}),
  };
}

export function buildPersonaStartRequest(
  persona: DemoPersona,
  referenceNowMs: number
): SessionStartRequest {
  return {
    stripe_customer_id: persona.stripeCustomerId,
    subscription_tier: persona.tier,
    subscription_status: persona.subscriptionStatus,
    last_active_date: utcIsoDaysAgo(persona.daysInactive, referenceNowMs),
    monthly_spend_usd: persona.monthlySpendUsd,
    ...(persona.customContext
      ? { custom_context: persona.customContext }
      : {}),
  };
}
