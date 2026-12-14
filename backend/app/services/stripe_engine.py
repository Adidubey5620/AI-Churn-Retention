"""Stripe action execution engine (Phase 2 + Phase 4A).

Implements:
- Subscription resolution from stripe_customer_id (status in 'active'/'trialing', highest MRR)
- Subscription pause via Pause Collection (behavior='void', max 3 months)
- Repeating coupon creation and subscription attachment (Stripe SDK v17 discounts syntax)
- Lite tier downsell via Subscription.modify_async(items=..., proration_behavior='none')
- Trial extension via Subscription.modify_async(trial_end=..., proration_behavior='none')
- End-of-period cancellation (cancel_at_period_end=True, never immediate)
- Retry once with 2s async delay on Stripe 429 / 5xx errors
- Mandatory compliance fallback to cancel_at_period_end on terminal 429/5xx/Stripe errors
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
TRIAL_MIN_DAYS = 7
RETRY_DELAY_SECONDS = 2.0

T = TypeVar("T")


class NoActiveSubscriptionError(Exception):
    """Raised when a Stripe customer has no active or trialing subscription."""

    def __init__(self, stripe_customer_id: str) -> None:
        self.stripe_customer_id = stripe_customer_id
        super().__init__(
            f"No active or trialing subscription found for customer {stripe_customer_id}"
        )


class AlreadyOnLitePlanError(Exception):
    """Raised when the subscriber's subscription is already on the tenant's Lite price."""

    def __init__(self, stripe_subscription_id: str, lite_price_id: str) -> None:
        self.stripe_subscription_id = stripe_subscription_id
        self.lite_price_id = lite_price_id
        super().__init__(
            f"Subscription {stripe_subscription_id} is already on Lite price {lite_price_id}"
        )


class StripeExecutionError(Exception):
    """Raised when a Stripe operation fails after all retries."""

    def __init__(self, message: str, error_log: dict[str, Any]) -> None:
        self.error_log = error_log
        super().__init__(message)


@dataclass(frozen=True)
class StripeResolutionResult:
    """Result of executing a retention or cancellation action in Stripe."""

    stripe_subscription_id: str
    outcome: Literal[
        "PAUSED",
        "DISCOUNTED",
        "DOWNGRADED",
        "TRIAL_EXTENDED",
        "CANCELLED",
    ]
    stripe_action_taken: str
    session_status: Literal["COMPLETED", "STRIPE_ERROR"]
    db_outcome: Literal[
        "PAUSED",
        "DISCOUNTED",
        "DOWNGRADED",
        "TRIAL_EXTENDED",
        "CANCELLED",
        "STRIPE_ERROR",
    ]
    confirmation_message: str
    onboarding_url: str | None = None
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


def _get_attr_or_key(obj: Any, key: str, default: Any = None) -> Any:
    """Safely read a key from StripeObject/dict without colliding with dict methods like .items()."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _subscription_mrr(sub: Any) -> int:
    """Compute monthly recurring revenue (in cents), normalizing yearly plans."""
    items_obj = _get_attr_or_key(sub, "items")
    items_data = _get_attr_or_key(items_obj, "data") if items_obj is not None else None
    if items_data:
        total = 0
        for item in items_data:
            price = _get_attr_or_key(item, "price")
            unit_amount = _get_attr_or_key(price, "unit_amount") or 0
            quantity = _get_attr_or_key(item, "quantity") or 1
            recurring = _get_attr_or_key(price, "recurring")
            interval = (
                _get_attr_or_key(recurring, "interval", "month")
                if recurring
                else "month"
            )
            interval_count = (
                (_get_attr_or_key(recurring, "interval_count") or 1)
                if recurring
                else 1
            )

            if interval == "year":
                monthly_amount = int(unit_amount) // (12 * int(interval_count))
            else:
                monthly_amount = int(unit_amount) // int(interval_count)

            total += monthly_amount * int(quantity)
        return total

    plan = _get_attr_or_key(sub, "plan")
    plan_amount = _get_attr_or_key(plan, "amount") or 0 if plan is not None else 0
    quantity = _get_attr_or_key(sub, "quantity") or 1
    return int(plan_amount) * int(quantity)


def _stripe_request_kwargs(
    stripe_account: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    """Return optional Stripe SDK request kwargs, omitting empty values."""
    kwargs: dict[str, str] = {}
    if stripe_account and stripe_account.strip():
        kwargs["stripe_account"] = stripe_account.strip()
    if idempotency_key and idempotency_key.strip():
        kwargs["idempotency_key"] = idempotency_key.strip()
    return kwargs


async def resolve_subscription_id(
    stripe_customer_id: str,
    *,
    stripe_account: str | None = None,
) -> str:
    """Fetch the active or trialing subscription for a Stripe customer (highest MRR if multiple)."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    subscriptions = await stripe.Subscription.list_async(
        customer=stripe_customer_id,
        status="all",
        limit=10,
        **_stripe_request_kwargs(stripe_account=stripe_account),
    )
    eligible = [
        sub
        for sub in subscriptions.data
        if _get_attr_or_key(sub, "status") in ("active", "trialing")
    ]

    if not eligible:
        raise NoActiveSubscriptionError(stripe_customer_id)

    if len(eligible) == 1:
        return str(_get_attr_or_key(eligible[0], "id"))

    best = max(eligible, key=_subscription_mrr)
    return str(_get_attr_or_key(best, "id"))


async def execute_pause(
    stripe_subscription_id: str,
    duration_months: int,
    *,
    idempotency_key: str | None = None,
    stripe_account: str | None = None,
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
    params.update(
        _stripe_request_kwargs(
            stripe_account=stripe_account,
            idempotency_key=idempotency_key,
        )
    )

    return await stripe.Subscription.modify_async(stripe_subscription_id, **params)


async def execute_discount(
    stripe_subscription_id: str,
    percent_off: int,
    duration_months: int,
    *,
    session_id: str | None = None,
    stripe_account: str | None = None,
    idempotency_key: str | None = None,
) -> stripe.Subscription:
    """Create a repeating Stripe coupon and attach it using SDK v17 discounts syntax."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    clamped_percent = max(
        DISCOUNT_MIN_PERCENT, min(int(percent_off), DISCOUNT_MAX_PERCENT)
    )
    clamped_months = max(
        DISCOUNT_MIN_MONTHS, min(int(duration_months), DISCOUNT_MAX_MONTHS)
    )

    if idempotency_key and idempotency_key.strip():
        base_key = idempotency_key.strip()
        coupon_key: str | None = f"{base_key}:coupon"
        sub_key: str | None = f"{base_key}:sub"
    elif session_id:
        coupon_key = f"{session_id}:coupon"
        sub_key = f"{session_id}:discount"
    else:
        coupon_key = None
        sub_key = None

    coupon_params: dict[str, Any] = {
        "percent_off": clamped_percent,
        "duration": "repeating",
        "duration_in_months": clamped_months,
        "name": f"Churn-Rescue {clamped_percent}% off for {clamped_months}mo",
    }
    coupon_params.update(
        _stripe_request_kwargs(
            stripe_account=stripe_account,
            idempotency_key=coupon_key,
        )
    )

    coupon = await stripe.Coupon.create_async(**coupon_params)

    modify_params: dict[str, Any] = {
        "discounts": [{"coupon": coupon.id}],
    }
    modify_params.update(
        _stripe_request_kwargs(
            stripe_account=stripe_account,
            idempotency_key=sub_key,
        )
    )

    return await stripe.Subscription.modify_async(
        stripe_subscription_id, **modify_params
    )


async def apply_downsell(
    stripe_subscription_id: str,
    lite_price_id: str,
    *,
    idempotency_key: str | None = None,
    stripe_account: str | None = None,
) -> stripe.Subscription:
    """Switch subscription item to tenant's configured Lite price without proration."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    sub = await stripe.Subscription.retrieve_async(
        stripe_subscription_id,
        **_stripe_request_kwargs(stripe_account=stripe_account),
    )
    first_item = sub["items"]["data"][0]  # Always index dict-style (never sub.items)
    item_id = first_item["id"]
    current_price_id = first_item["price"]["id"]

    if current_price_id == lite_price_id:
        raise AlreadyOnLitePlanError(stripe_subscription_id, lite_price_id)

    params: dict[str, Any] = {
        "items": [{"id": item_id, "price": lite_price_id}],
        "proration_behavior": "none",
    }
    params.update(
        _stripe_request_kwargs(
            stripe_account=stripe_account,
            idempotency_key=idempotency_key,
        )
    )

    return await stripe.Subscription.modify_async(stripe_subscription_id, **params)


async def apply_trial_extension(
    stripe_subscription_id: str,
    extension_days: int,
    *,
    max_days: int = 21,
    idempotency_key: str | None = None,
    stripe_account: str | None = None,
) -> stripe.Subscription:
    """Extend trial_end from max(now, existing_trial_end) without proration."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    clamped_days = max(TRIAL_MIN_DAYS, min(int(extension_days), int(max_days)))

    sub = await stripe.Subscription.retrieve_async(
        stripe_subscription_id,
        **_stripe_request_kwargs(stripe_account=stripe_account),
    )
    now_ts = int(datetime.now(tz=timezone.utc).timestamp())
    existing_trial_end = int(_get_attr_or_key(sub, "trial_end") or 0)
    base_ts = max(now_ts, existing_trial_end)
    new_ts = base_ts + clamped_days * 86400

    params: dict[str, Any] = {
        "trial_end": new_ts,
        "proration_behavior": "none",
    }
    params.update(
        _stripe_request_kwargs(
            stripe_account=stripe_account,
            idempotency_key=idempotency_key,
        )
    )

    return await stripe.Subscription.modify_async(stripe_subscription_id, **params)


async def execute_cancel(
    stripe_subscription_id: str,
    *,
    idempotency_key: str | None = None,
    stripe_account: str | None = None,
) -> stripe.Subscription:
    """Cancel subscription at the end of the current billing period (never immediate)."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    params: dict[str, Any] = {"cancel_at_period_end": True}
    params.update(
        _stripe_request_kwargs(
            stripe_account=stripe_account,
            idempotency_key=idempotency_key,
        )
    )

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
    lite_price_id: str | None = None,
    lite_plan_name: str | None = None,
    trial_extension_days: int = 14,
    max_trial_extension_days: int = 21,
    onboarding_url: str | None = None,
    stripe_account: str | None = None,
    idempotency_key: str | None = None,
) -> StripeResolutionResult:
    """Route classified intent + user decision to Stripe with retry & compliance fallback."""
    key_prefix = (idempotency_key.strip() if idempotency_key else "") or session_id
    sub_id = existing_subscription_id
    if not sub_id:
        sub_id = await _run_with_retry(
            lambda: resolve_subscription_id(
                stripe_customer_id,
                stripe_account=stripe_account,
            ),
            action="resolve_subscription",
            session_id=session_id,
        )

    # --- Pause accepted ---
    if intent == ChurnIntent.OFFER_PAUSE and user_decision == "ACCEPT":
        clamped_months = max(1, min(int(pause_duration_months), PAUSE_MAX_MONTHS))
        try:
            await _run_with_retry(
                lambda: execute_pause(
                    sub_id,
                    clamped_months,
                    idempotency_key=f"{key_prefix}:pause",
                    stripe_account=stripe_account,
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
                stripe_account=stripe_account,
                idempotency_key=idempotency_key,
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
                    stripe_account=stripe_account,
                    idempotency_key=idempotency_key,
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
                stripe_account=stripe_account,
                idempotency_key=idempotency_key,
            )

    # --- Downsell accepted (Offer 2) ---
    if intent == ChurnIntent.OFFER_DOWNSELL and user_decision == "ACCEPT":
        if not lite_price_id:
            raise StripeExecutionError(
                "Tenant Lite price is not configured",
                error_log={
                    "action": "switch_price",
                    "session_id": session_id,
                    "subscription_id": sub_id,
                    "error_type": "ConfigurationError",
                    "message": "lite_price_id is not configured on tenant",
                    "timestamp": datetime.now(tz=timezone.utc).isoformat(),
                },
            )
        plan_label = lite_plan_name or "Lite Plan"
        try:
            await _run_with_retry(
                lambda: apply_downsell(
                    sub_id,
                    lite_price_id,
                    idempotency_key=f"{key_prefix}:downsell",
                    stripe_account=stripe_account,
                ),
                action="switch_price",
                subscription_id=sub_id,
                session_id=session_id,
            )
            return StripeResolutionResult(
                stripe_subscription_id=sub_id,
                outcome="DOWNGRADED",
                stripe_action_taken="switch_price",
                session_status="COMPLETED",
                db_outcome="DOWNGRADED",
                confirmation_message=(
                    f"Done! You've been switched to the {plan_label} with no "
                    f"proration charge today. Welcome to a lighter fit!"
                ),
            )
        except StripeExecutionError as exc:
            return await _execute_mandatory_fallback_cancel(
                session_id=session_id,
                sub_id=sub_id,
                primary_error=exc,
                stripe_account=stripe_account,
                idempotency_key=idempotency_key,
            )

    # --- Trial extension accepted (Offer 3) ---
    if intent == ChurnIntent.OFFER_TRIAL_EXTENSION and user_decision == "ACCEPT":
        clamped_days = max(
            TRIAL_MIN_DAYS, min(int(trial_extension_days), int(max_trial_extension_days))
        )
        try:
            await _run_with_retry(
                lambda: apply_trial_extension(
                    sub_id,
                    clamped_days,
                    max_days=max_trial_extension_days,
                    idempotency_key=f"{key_prefix}:trial_extension",
                    stripe_account=stripe_account,
                ),
                action="extend_trial",
                subscription_id=sub_id,
                session_id=session_id,
            )
            return StripeResolutionResult(
                stripe_subscription_id=sub_id,
                outcome="TRIAL_EXTENDED",
                stripe_action_taken="extend_trial",
                session_status="COMPLETED",
                db_outcome="TRIAL_EXTENDED",
                onboarding_url=onboarding_url,
                confirmation_message=(
                    f"You're all set — we've added {clamped_days} extra days to your "
                    f"trial at $0 so you have plenty of time to finish setting up."
                ),
            )
        except StripeExecutionError as exc:
            return await _execute_mandatory_fallback_cancel(
                session_id=session_id,
                sub_id=sub_id,
                primary_error=exc,
                stripe_account=stripe_account,
                idempotency_key=idempotency_key,
            )

    # --- Decline retention offer OR direct PROCESS_CANCEL ---
    await _run_with_retry(
        lambda: execute_cancel(
            sub_id,
            idempotency_key=f"{key_prefix}:cancel",
            stripe_account=stripe_account,
        ),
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
    stripe_account: str | None = None,
    idempotency_key: str | None = None,
) -> StripeResolutionResult:
    """Mandatory compliance fallback: cancel at period end if retention mutation fails."""
    key_prefix = (idempotency_key.strip() if idempotency_key else "") or session_id
    error_log = dict(primary_error.error_log)
    try:
        await _run_with_retry(
            lambda: execute_cancel(
                sub_id,
                idempotency_key=f"{key_prefix}:fallback_cancel",
                stripe_account=stripe_account,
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
