import type {
  ChurnIntent,
  SuggestedAction,
  UserDecision,
} from "@/types/api";

const DEFAULT_DEMO_SUB_ID = "sub_demo1234567890";

/**
 * Generate the exact Stripe Python SDK v17 async call executed on FastAPI for
 * each retention intent, used by the homepage Engine Inspector and demo preview.
 */
export function buildSimulatedStripeSnippet(
  decision: UserDecision,
  intent: ChurnIntent,
  suggestedAction?: SuggestedAction | null,
  subscriptionId: string = DEFAULT_DEMO_SUB_ID
): string {
  if (decision === "DECLINE" || intent === "PROCESS_CANCEL") {
    return [
      "await stripe.Subscription.modify_async(",
      `    "${subscriptionId}",`,
      "    cancel_at_period_end=True,",
      ")",
    ].join("\n");
  }

  switch (intent) {
    case "OFFER_PAUSE": {
      const months = Math.max(
        1,
        Math.min(Math.trunc(suggestedAction?.pause_duration_months ?? 3), 3)
      );
      const resumeAtTs =
        Math.floor(Date.now() / 1000) + months * 30 * 86400;
      return [
        "await stripe.Subscription.modify_async(",
        `    "${subscriptionId}",`,
        `    pause_collection={"behavior": "void", "resumes_at": ${resumeAtTs}},`,
        ")",
      ].join("\n");
    }

    case "OFFER_DISCOUNT": {
      const percent = Math.max(
        5,
        Math.min(Math.trunc(suggestedAction?.discount_percent ?? 20), 30)
      );
      const months = Math.max(
        1,
        Math.min(Math.trunc(suggestedAction?.discount_duration_months ?? 3), 3)
      );
      return [
        "coupon = await stripe.Coupon.create_async(",
        `    percent_off=${percent},`,
        '    duration="repeating",',
        `    duration_in_months=${months},`,
        `    name="Churn-Rescue ${percent}% off for ${months}mo",`,
        ")",
        "await stripe.Subscription.modify_async(",
        `    "${subscriptionId}",`,
        '    discounts=[{"coupon": coupon.id}],',
        ")",
      ].join("\n");
    }

    case "OFFER_DOWNSELL": {
      return [
        'item_id = sub["items"]["data"][0]["id"]',
        "await stripe.Subscription.modify_async(",
        `    "${subscriptionId}",`,
        '    items=[{"id": item_id, "price": tenant.lite_price_id}],',
        '    proration_behavior="none",',
        ")",
      ].join("\n");
    }

    case "OFFER_TRIAL_EXTENSION": {
      const days = Math.max(
        7,
        Math.min(Math.trunc(suggestedAction?.trial_extension_days ?? 14), 21)
      );
      return [
        "base_ts = max(now_ts, int(sub.get('trial_end') or 0))",
        "await stripe.Subscription.modify_async(",
        `    "${subscriptionId}",`,
        `    trial_end=base_ts + ${days} * 86400,`,
        '    proration_behavior="none",',
        ")",
      ].join("\n");
    }
  }
}
