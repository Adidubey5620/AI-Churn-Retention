"""Telemetry context assembly for Gemini prompts.

Calculates days_inactive from last_active_date and
assembles the structured context dict injected into
the Gemini system prompt.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.tenant import Tenant


INACTIVE_THRESHOLD_DAYS = 14  # B2B ghosting signal (approved 2026-11-30)
PAUSE_MAX_MONTHS = 3          # Hard cap (approved 2026-11-30)


def calculate_days_inactive(last_active_date: date) -> int:
    """Return the number of calendar days since last_active_date (UTC today)."""
    today = datetime.now(tz=timezone.utc).date()
    return (today - last_active_date).days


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
