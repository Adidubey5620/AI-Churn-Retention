"""Telemetry context assembly for Gemini prompts.

Calculates days_inactive from last_active_date and
assembles the structured context dict injected into
the Gemini system prompt.
"""

from __future__ import annotations

from datetime import date, datetime, timezone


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
) -> dict:
    """Build a structured telemetry dict for injection into the Gemini prompt.

    Returns:
        dict with all subscriber context fields including days_inactive.
    """
    days_inactive = calculate_days_inactive(last_active_date)
    return {
        "stripe_customer_id": stripe_customer_id,
        "subscription_tier": subscription_tier,
        "monthly_spend_usd": monthly_spend_usd,
        "last_active_date": last_active_date.isoformat(),
        "days_inactive": days_inactive,
        "is_inactive": days_inactive > INACTIVE_THRESHOLD_DAYS,
        "custom_context": custom_context or {},
    }
