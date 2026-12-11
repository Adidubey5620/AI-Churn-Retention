"""Telemetry context assembly for Gemini prompts.

Calculates days_inactive from last_active_date and
assembles the structured context dict injected into
the Gemini system prompt.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING

from app.schemas.intent import ChurnIntent

if TYPE_CHECKING:
    from app.models.tenant import Tenant


INACTIVE_THRESHOLD_DAYS = 14  # B2B ghosting signal (approved 2026-11-30)
PAUSE_MAX_MONTHS = 3          # Hard cap (approved 2026-11-30)


def calculate_days_inactive(last_active_date: date) -> int:
    """Return non-negative UTC calendar days elapsed since last_active_date."""
    today = datetime.now(tz=timezone.utc).date()
    return max((today - last_active_date).days, 0)


def build_opening_message(
    subscription_tier: str | None = None,
    subscription_status: str | None = None,
    days_inactive: int | None = None,
    custom_context: dict[str, str] | None = None,
    allowed_intents: Collection[ChurnIntent] | None = None,
) -> str:
    """Generate the deterministic Turn-1 greeting (no LLM call; mirrored in frontend)."""
    if (subscription_status or "").strip().lower() == "trialing" and (
        allowed_intents is None or ChurnIntent.OFFER_TRIAL_EXTENSION in allowed_intents
    ):
        return (
            "I noticed you're still on your trial—did you run into a setup "
            "blocker, or do you just need a bit more time to evaluate?"
        )

    usage_note = (custom_context or {}).get("usage_note")
    if (
        isinstance(usage_note, str)
        and usage_note.strip()
        and (allowed_intents is None or ChurnIntent.OFFER_DOWNSELL in allowed_intents)
    ):
        return (
            "I noticed you're only using part of your current plan—are you "
            "looking to cut down unused capacity, or did something else change?"
        )

    if days_inactive is not None and days_inactive > INACTIVE_THRESHOLD_DAYS:
        return (
            "I noticed you haven't logged in for a few weeks—are you wrapping "
            "up a project, taking a break, or running into something we can help with?"
        )

    plan_label = (subscription_tier or "").strip() or "subscription"
    return (
        f"Before you cancel your {plan_label}, what's the main reason it's no "
        "longer working for you?"
    )


def build_telemetry_context(
    stripe_customer_id: str,
    subscription_tier: str,
    monthly_spend_usd: float,
    last_active_date: date,
    custom_context: dict[str, str] | None = None,
    subscription_status: str | None = None,
    tenant: Tenant | None = None,
) -> dict:
    """Build a structured telemetry dict for injection into the Gemini prompt."""
    days_inactive = calculate_days_inactive(last_active_date)

    lite_tier_summary = "Not configured"
    onboarding_url: str | None = None
    max_trial_extension_days = 21

    if tenant is not None:
        if tenant.lite_price_id:
            plan_name = tenant.lite_plan_name or "Lite Plan"
            if tenant.lite_plan_price_usd is not None:
                lite_tier_summary = f"{plan_name} (${float(tenant.lite_plan_price_usd):.2f}/mo)"
            else:
                lite_tier_summary = plan_name
        onboarding_url = tenant.onboarding_url
        max_trial_extension_days = tenant.max_trial_extension_days

    return {
        "stripe_customer_id": stripe_customer_id,
        "subscription_tier": subscription_tier,
        "subscription_status": subscription_status,
        "monthly_spend_usd": monthly_spend_usd,
        "last_active_date": last_active_date.isoformat(),
        "days_inactive": days_inactive,
        "is_inactive": days_inactive > INACTIVE_THRESHOLD_DAYS,
        "lite_tier_summary": lite_tier_summary,
        "onboarding_url": onboarding_url,
        "max_trial_extension_days": max_trial_extension_days,
        "custom_context": custom_context or {},
    }
