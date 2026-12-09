"""Stripe action execution engine (Phase 2).

Implements:
- Subscription resolution from stripe_customer_id (highest MRR if multiple)
- Subscription pause via Pause Collection (behavior='void', max 3 months)
- Repeating coupon creation and subscription attachment (Stripe SDK v17 discounts syntax)
- End-of-period cancellation (cancel_at_period_end=True, never immediate)
- Retry once with 2s async delay on Stripe 429 / 5xx errors
- Mandatory compliance fallback to cancel_at_period_end if pause/discount fails
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Literal, TypeVar

import stripe
import structlog

from app.config import settings
from app.schemas.intent import ChurnIntent
from app.services.telemetry import PAUSE_MAX_MONTHS

logger = structlog.get_logger(__name__)

# Configure Stripe API key once at module load
stripe.api_key = settings.STRIPE_SECRET_KEY

DISCOUNT_MIN_PERCENT = 5
DISCOUNT_MAX_PERCENT = 30
DISCOUNT_MIN_MONTHS = 1
DISCOUNT_MAX_MONTHS = 3
RETRY_DELAY_SECONDS = 2.0

T = TypeVar("T")


class NoActiveSubscriptionError(Exception):
    """Raised when a Stripe customer has no active subscription."""

    def __init__(self, stripe_customer_id: str) -> None:
        self.stripe_customer_id = stripe_customer_id
        super().__init__(f"No active subscription found for customer {stripe_customer_id}")


class StripeExecutionError(Exception):
    """Raised when a Stripe operation fails after all retries."""

    def __init__(self, message: str, error_log: dict[str, Any]) -> None:
        self.error_log = error_log
        super().__init__(message)


@dataclass(frozen=True)
class StripeResolutionResult:
    """Result of executing a retention or cancellation action in Stripe."""

    stripe_subscription_id: str
    outcome: Literal["PAUSED", "DISCOUNTED", "CANCELLED"]
    stripe_action_taken: str
    session_status: Literal["COMPLETED", "STRIPE_ERROR"]
    db_outcome: Literal["PAUSED", "DISCOUNTED", "CANCELLED", "STRIPE_ERROR"]
    confirmation_message: str
    stripe_error_log: dict[str, Any] | None = None


def _is_retryable_stripe_error(exc: Exception) -> bool:
    """Return True if the Stripe error is a 429 rate limit or 5xx/connection error."""
    if isinstance(exc, (stripe.RateLimitError, stripe.APIConnectionError)):
        return True
    http_status = getattr(exc, "http_status", None)
    if http_status is not None and (http_status == 429 or 500 <= http_status < 600):
        return True
    return False


def _build_error_log(
    exc: Exception,
    *,
    action: str,
    subscription_id: str | None,
    session_id: str | None,
) -> dict[str, Any]:
    """Build a structured JSON-serializable error payload for churn_sessions.stripe_error_log."""
    return {
        "action": action,
        "session_id": session_id,
        "subscription_id": subscription_id,
        "error_type": type(exc).__name__,
        "error_code": getattr(exc, "code", None),
        "http_status": getattr(exc, "http_status", None),
        "message": str(exc),
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
    }


async def _run_with_retry(
    operation: Callable[[], Awaitable[T]],
    *,
    action: str,
    subscription_id: str | None = None,
    session_id: str | None = None,
) -> T:
    """Execute a Stripe async call with 1 retry (2s async sleep) on 429/5xx errors."""
    for attempt in range(2):
        try:
            return await operation()
        except stripe.StripeError as exc:
            is_retryable = _is_retryable_stripe_error(exc)
            if attempt == 0 and is_retryable:
                logger.warning(
                    "stripe_retry_scheduled",
                    action=action,
                    session_id=session_id,
                    subscription_id=subscription_id,
                    http_status=getattr(exc, "http_status", None),
                    error=str(exc),
                    delay_seconds=RETRY_DELAY_SECONDS,
                )
                await asyncio.sleep(RETRY_DELAY_SECONDS)
                continue

            error_log = _build_error_log(
                exc,
                action=action,
                subscription_id=subscription_id,
                session_id=session_id,
            )
            logger.error("stripe_execution_failed", **error_log)
            raise StripeExecutionError(
                f"Stripe {action} failed: {exc}",
                error_log=error_log,
            ) from exc

    raise AssertionError("Unreachable")  # pragma: no cover


# def _subscription_mrr(sub: Any) -> int:
#     """Compute monthly recurring revenue (in cents) safely across Stripe SDK shapes."""
#     items_obj = getattr(sub, "items", None)
#     items_data = getattr(items_obj, "data", None) if items_obj is not None else None
#     if items_data:
#         total = 0
#         for item in items_data:
#             price = getattr(item, "price", None)
#             unit_amount = getattr(price, "unit_amount", None) or 0
#             quantity = getattr(item, "quantity", None) or 1
#             total += int(unit_amount) * int(quantity)
#         return total

#     plan = getattr(sub, "plan", None)
#     plan_amount = getattr(plan, "amount", None) or 0 if plan is not None else 0
#     quantity = getattr(sub, "quantity", None) or 1
#     return int(plan_amount) * int(quantity)


def _subscription_mrr(sub: Any) -> int:
    """Compute monthly recurring revenue (in cents), normalizing yearly plans."""
    items_obj = getattr(sub, "items", None)
    items_data = getattr(items_obj, "data", None) if items_obj is not None else None
    if items_data:
        total = 0
        for item in items_data:
            price = getattr(item, "price", None)
            unit_amount = getattr(price, "unit_amount", None) or 0
            quantity = getattr(item, "quantity", None) or 1
            recurring = getattr(price, "recurring", None)
            interval = getattr(recurring, "interval", "month") if recurring else "month"
            interval_count = getattr(recurring, "interval_count", 1) or 1 if recurring else 1

            if interval == "year":
                monthly_amount = int(unit_amount) // (12 * int(interval_count))
            else:
                monthly_amount = int(unit_amount) // int(interval_count)

            total += monthly_amount * int(quantity)
        return total

    plan = getattr(sub, "plan", None)
    plan_amount = getattr(plan, "amount", None) or 0 if plan is not None else 0
    quantity = getattr(sub, "quantity", None) or 1
    return int(plan_amount) * int(quantity)


async def resolve_subscription_id(stripe_customer_id: str) -> str:
    """Fetch the active subscription for a Stripe customer (highest MRR if multiple)."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    subscriptions = await stripe.Subscription.list_async(
        customer=stripe_customer_id,
        status="active",
        limit=5,
    )

    if not subscriptions.data:
        raise NoActiveSubscriptionError(stripe_customer_id)

    if len(subscriptions.data) == 1:
        return subscriptions.data[0].id

    return max(subscriptions.data, key=_subscription_mrr).id


async def execute_pause(
    stripe_subscription_id: str,
    duration_months: int,
    *,
    idempotency_key: str | None = None,
) -> stripe.Subscription:
    """Pause billing collection on a subscription for 1..3 months (behavior='void')."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    clamped_months = max(1, min(int(duration_months), PAUSE_MAX_MONTHS))
    resume_date = datetime.now(tz=timezone.utc) + timedelta(days=clamped_months * 30)

    params: dict[str, Any] = {
        "pause_collection": {
            "behavior": "void",
            "resumes_at": int(resume_date.timestamp()),
        },
    }
    if idempotency_key:
        params["idempotency_key"] = idempotency_key

    return await stripe.Subscription.modify_async(stripe_subscription_id, **params)


async def execute_discount(
    stripe_subscription_id: str,
    percent_off: int,
    duration_months: int,
    *,
    session_id: str | None = None,
) -> stripe.Subscription:
    """Create a repeating Stripe coupon and attach it using SDK v17 discounts syntax."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    clamped_percent = max(
        DISCOUNT_MIN_PERCENT, min(int(percent_off), DISCOUNT_MAX_PERCENT)
    )
    clamped_months = max(
        DISCOUNT_MIN_MONTHS, min(int(duration_months), DISCOUNT_MAX_MONTHS)
    )

    coupon_params: dict[str, Any] = {
        "percent_off": clamped_percent,
        "duration": "repeating",
        "duration_in_months": clamped_months,
        "name": f"Churn-Rescue {clamped_percent}% off for {clamped_months}mo",
    }
    if session_id:
        coupon_params["idempotency_key"] = f"{session_id}:coupon"

    coupon = await stripe.Coupon.create_async(**coupon_params)

    modify_params: dict[str, Any] = {
        "discounts": [{"coupon": coupon.id}],
    }
    if session_id:
        modify_params["idempotency_key"] = f"{session_id}:discount"

    return await stripe.Subscription.modify_async(
        stripe_subscription_id, **modify_params
    )


async def execute_cancel(
    stripe_subscription_id: str,
    *,
    idempotency_key: str | None = None,
) -> stripe.Subscription:
    """Cancel subscription at the end of the current billing period (never immediate)."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    params: dict[str, Any] = {"cancel_at_period_end": True}
    if idempotency_key:
        params["idempotency_key"] = idempotency_key

    return await stripe.Subscription.modify_async(stripe_subscription_id, **params)


async def resolve_stripe_action(
    *,
    session_id: str,
    stripe_customer_id: str,
    existing_subscription_id: str | None,
    intent: ChurnIntent,
    user_decision: Literal["ACCEPT", "DECLINE"],
    pause_duration_months: int = 3,
    discount_percent: int = 20,
    discount_duration_months: int = 3,
) -> StripeResolutionResult:
    """Route classified intent + user decision to Stripe with retry & compliance fallback."""
    sub_id = existing_subscription_id
    if not sub_id:
        sub_id = await _run_with_retry(
            lambda: resolve_subscription_id(stripe_customer_id),
            action="resolve_subscription",
            session_id=session_id,
        )

    # --- Pause accepted ---
    if intent == ChurnIntent.OFFER_PAUSE and user_decision == "ACCEPT":
        clamped_months = max(1, min(int(pause_duration_months), PAUSE_MAX_MONTHS))
        resumes_at = int(  # <-- ADD THIS BEFORE _run_with_retry
            (datetime.now(tz=timezone.utc) + timedelta(days=clamped_months * 30)).timestamp()
        )
        try:
            await _run_with_retry(
                lambda: execute_pause(
                    sub_id,
                    clamped_months,
                    idempotency_key=f"{session_id}:pause",
                ),
                action="pause_collection",
                subscription_id=sub_id,
                session_id=session_id,
            )
            return StripeResolutionResult(
                stripe_subscription_id=sub_id,
                outcome="PAUSED",
                stripe_action_taken="pause_collection",
                session_status="COMPLETED",
                db_outcome="PAUSED",
                confirmation_message=(
                    f"Done! Your subscription is paused for {clamped_months} "
                    f"month{'s' if clamped_months != 1 else ''}. No charges will occur "
                    f"during that time, and your data remains safe."
                ),
            )
        except StripeExecutionError as exc:
            return await _execute_mandatory_fallback_cancel(
                session_id=session_id,
                sub_id=sub_id,
                primary_error=exc,
            )

    # --- Discount accepted ---
    if intent == ChurnIntent.OFFER_DISCOUNT and user_decision == "ACCEPT":
        clamped_percent = max(
            DISCOUNT_MIN_PERCENT, min(int(discount_percent), DISCOUNT_MAX_PERCENT)
        )
        clamped_months = max(
            DISCOUNT_MIN_MONTHS, min(int(discount_duration_months), DISCOUNT_MAX_MONTHS)
        )
        try:
            await _run_with_retry(
                lambda: execute_discount(
                    sub_id,
                    clamped_percent,
                    clamped_months,
                    session_id=session_id,
                ),
                action="apply_coupon",
                subscription_id=sub_id,
                session_id=session_id,
            )
            return StripeResolutionResult(
                stripe_subscription_id=sub_id,
                outcome="DISCOUNTED",
                stripe_action_taken="apply_coupon",
                session_status="COMPLETED",
                db_outcome="DISCOUNTED",
                confirmation_message=(
                    f"Applied! You'll get {clamped_percent}% off for the next "
                    f"{clamped_months} month{'s' if clamped_months != 1 else ''}. "
                    f"Thanks for sticking with us!"
                ),
            )
        except StripeExecutionError as exc:
            return await _execute_mandatory_fallback_cancel(
                session_id=session_id,
                sub_id=sub_id,
                primary_error=exc,
            )

    # --- Decline retention offer OR direct PROCESS_CANCEL ---
    await _run_with_retry(
        lambda: execute_cancel(sub_id, idempotency_key=f"{session_id}:cancel"),
        action="cancel_at_period_end",
        subscription_id=sub_id,
        session_id=session_id,
    )
    return StripeResolutionResult(
        stripe_subscription_id=sub_id,
        outcome="CANCELLED",
        stripe_action_taken="cancel_at_period_end",
        session_status="COMPLETED",
        db_outcome="CANCELLED",
        confirmation_message=(
            "Your subscription has been cancelled and will remain active until the "
            "end of your current billing period. We're sorry to see you go!"
        ),
    )


async def _execute_mandatory_fallback_cancel(
    *,
    session_id: str,
    sub_id: str,
    primary_error: StripeExecutionError,
) -> StripeResolutionResult:
    """Mandatory compliance fallback: cancel at period end if pause/discount fails."""
    error_log = dict(primary_error.error_log)
    try:
        await _run_with_retry(
            lambda: execute_cancel(
                sub_id,
                idempotency_key=f"{session_id}:fallback_cancel",
            ),
            action="fallback_cancel_at_period_end",
            subscription_id=sub_id,
            session_id=session_id,
        )
        error_log["fallback_cancel_succeeded"] = True
        logger.warning(
            "stripe_fallback_cancel_executed",
            session_id=session_id,
            subscription_id=sub_id,
            original_action=error_log.get("action"),
        )
        return StripeResolutionResult(
            stripe_subscription_id=sub_id,
            outcome="CANCELLED",
            stripe_action_taken="fallback_cancel_at_period_end",
            session_status="STRIPE_ERROR",
            db_outcome="STRIPE_ERROR",
            confirmation_message=(
                "Your subscription has been cancelled at the end of your current "
                "billing period. We've also logged a note for our team to follow up."
            ),
            stripe_error_log=error_log,
        )
    except StripeExecutionError as fallback_exc:
        error_log["fallback_cancel_succeeded"] = False
        error_log["fallback_error"] = fallback_exc.error_log
        raise StripeExecutionError(
            "Both primary retention action and fallback cancellation failed",
            error_log=error_log,
        ) from fallback_exc
