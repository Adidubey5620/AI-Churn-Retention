"""Platform Stripe billing service (Customer, Checkout, Billing Portal, and Sync).

All calls run strictly on the Churn-Rescue platform Stripe account (settings.STRIPE_SECRET_KEY)
and MUST NEVER pass a connected tenant's stripe_account kwarg.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
import stripe
import structlog

from app.config import settings
from app.models.tenant import Tenant

logger = structlog.get_logger(__name__)

STRIPE_BILLING_STATUS_MAP: dict[str, str] = {
    "active": "ACTIVE",
    "trialing": "ACTIVE",
    "past_due": "PAST_DUE",
    "unpaid": "PAST_DUE",
    "incomplete": "PAST_DUE",
    "canceled": "CANCELLED",
    "incomplete_expired": "CANCELLED",
}


class BillingSyncForbiddenError(Exception):
    """Raised when a Checkout Session does not belong to the authenticated tenant."""


def _as_dict(obj: Any) -> dict[str, Any]:
    """Safely convert a StripeObject or Mapping to a plain dict without calling .get() on raw StripeObject."""
    if obj is None:
        return {}
    if hasattr(obj, "to_dict"):
        converted = obj.to_dict()
        return converted if isinstance(converted, dict) else {}
    if isinstance(obj, Mapping):
        return dict(obj)
    return {}


def _extract_stripe_field(obj: Any, key: str) -> str:
    data = _as_dict(obj)
    if data:
        return str(data.get(key) or "").strip()
    return str(getattr(obj, key, None) or "").strip()


def _extract_stripe_id(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    data = _as_dict(value)
    if data:
        return str(data.get("id") or "").strip()
    return str(getattr(value, "id", None) or "").strip()


def extract_checkout_session_tenant_id(stripe_session: Any) -> UUID | None:
    """Resolve and validate tenant UUID from Checkout Session metadata or client_reference_id."""
    session_dict = _as_dict(stripe_session)
    metadata = _as_dict(session_dict.get("metadata"))
    raw_tenant_id = metadata.get("tenant_id")
    if not raw_tenant_id:
        raw_tenant_id = session_dict.get("client_reference_id")
    if not raw_tenant_id and not session_dict:
        raw_meta = getattr(stripe_session, "metadata", None)
        raw_tenant_id = _as_dict(raw_meta).get("tenant_id") or getattr(
            stripe_session, "client_reference_id", None
        )

    try:
        return UUID(str(raw_tenant_id).strip())
    except (ValueError, TypeError, AttributeError):
        return None


async def activate_platform_billing_from_session(
    db: AsyncSession,
    tenant: Tenant,
    stripe_session: Any,
    *,
    require_complete_and_paid: bool = True,
) -> bool:
    """Idempotently activate/sync tenant platform billing from a verified Checkout Session.

    Returns True when the session represents a fulfilled subscription checkout and the
    tenant record matches that active/synced state; returns False if the session is
    not yet complete/paid or is not a subscription session.
    """
    session_dict = _as_dict(stripe_session)
    mode = str(session_dict.get("mode") or "").strip().lower()
    if mode and mode != "subscription":
        return False

    raw_status = str(session_dict.get("status") or "").strip().lower()
    raw_payment_status = str(session_dict.get("payment_status") or "").strip().lower()

    if require_complete_and_paid:
        if raw_status != "complete" or raw_payment_status not in (
            "paid",
            "no_payment_required",
        ):
            return False
    else:
        if raw_status and raw_status != "complete":
            return False
        if raw_payment_status == "unpaid":
            return False

    customer_id = _extract_stripe_id(session_dict.get("customer"))
    subscription_raw = session_dict.get("subscription")
    subscription_id = _extract_stripe_id(subscription_raw)

    target_status = "ACTIVE"
    if subscription_raw is not None and not isinstance(subscription_raw, str):
        sub_dict = _as_dict(subscription_raw)
        sub_status = str(sub_dict.get("status") or "").strip().lower()
        if sub_status in STRIPE_BILLING_STATUS_MAP:
            target_status = STRIPE_BILLING_STATUS_MAP[sub_status]

    changed = False
    if customer_id and tenant.billing_customer_id != customer_id:
        tenant.billing_customer_id = customer_id
        changed = True
    if subscription_id and tenant.billing_subscription_id != subscription_id:
        tenant.billing_subscription_id = subscription_id
        changed = True
    if tenant.billing_status != target_status:
        tenant.billing_status = target_status
        changed = True

    if changed:
        tenant.updated_at = datetime.now(tz=timezone.utc)
        await db.commit()

    return True


async def ensure_platform_customer(
    db: AsyncSession,
    tenant: Tenant,
    founder_email: str,
) -> str:
    """Return existing platform billing_customer_id or create and persist a new Stripe Customer."""
    if tenant.billing_customer_id:
        return tenant.billing_customer_id

    stripe.api_key = settings.STRIPE_SECRET_KEY
    customer = await stripe.Customer.create_async(
        email=founder_email,
        name=tenant.company_name,
        metadata={"tenant_id": str(tenant.id)},
    )
    customer_id = _extract_stripe_field(customer, "id")
    if not customer_id:
        raise stripe.APIConnectionError("Stripe Customer response missing id")

    tenant.billing_customer_id = customer_id
    tenant.updated_at = datetime.now(tz=timezone.utc)
    await db.commit()

    logger.info(
        "platform_billing_customer_created",
        tenant_id=str(tenant.id),
        billing_customer_id=customer_id,
    )
    return customer_id


async def create_platform_checkout_session(
    *,
    customer_id: str,
    tenant_id: UUID,
    price_id: str,
    frontend_app_url: str,
) -> tuple[str, str]:
    """Create a Stripe Subscription Checkout Session on the platform account."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    base = frontend_app_url.strip().rstrip("/")
    session = await stripe.checkout.Session.create_async(
        mode="subscription",
        customer=customer_id,
        line_items=[{"price": price_id, "quantity": 1}],
        client_reference_id=str(tenant_id),
        metadata={"tenant_id": str(tenant_id)},
        subscription_data={"metadata": {"tenant_id": str(tenant_id)}},
        success_url=f"{base}/dashboard/billing?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{base}/dashboard/billing?checkout=cancelled",
    )
    session_id = _extract_stripe_field(session, "id")
    checkout_url = _extract_stripe_field(session, "url")
    if not session_id or not checkout_url:
        raise stripe.APIConnectionError("Stripe Checkout Session missing id or url")
    return session_id, checkout_url


async def create_platform_billing_portal_session(
    *,
    customer_id: str,
    frontend_app_url: str,
) -> str:
    """Create a Stripe Billing Portal Session on the platform account."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    base = frontend_app_url.strip().rstrip("/")
    portal_session = await stripe.billing_portal.Session.create_async(
        customer=customer_id,
        return_url=f"{base}/dashboard/billing",
    )
    portal_url = _extract_stripe_field(portal_session, "url")
    if not portal_url:
        raise stripe.APIConnectionError("Stripe Billing Portal Session missing url")
    return portal_url


async def sync_platform_billing_for_tenant(
    db: AsyncSession,
    tenant: Tenant,
    *,
    session_id: str | None = None,
) -> tuple[bool, str]:
    """Verify and sync platform billing directly against Stripe on the platform account.

    If `session_id` is supplied, retrieves that Checkout Session, enforces tenant
    ownership (`metadata.tenant_id` or `client_reference_id`), and activates billing
    via the shared idempotent helper when complete and paid.

    If `session_id` is omitted, checks Stripe for an active/trialing platform
    subscription on `tenant.billing_customer_id`, falling back to recent completed
    Checkout Sessions with matching `tenant_id`.
    """
    stripe.api_key = settings.STRIPE_SECRET_KEY

    if session_id:
        stripe_session = await stripe.checkout.Session.retrieve_async(
            session_id,
            expand=["subscription"],
        )
        session_tenant_id = extract_checkout_session_tenant_id(stripe_session)
        if session_tenant_id != tenant.id:
            raise BillingSyncForbiddenError(
                "Checkout session does not belong to this workspace."
            )

        fulfilled = await activate_platform_billing_from_session(
            db,
            tenant,
            stripe_session,
            require_complete_and_paid=True,
        )
        if not fulfilled:
            return False, "Checkout session has not completed payment yet."

        logger.info(
            "platform_billing_synced_from_session",
            tenant_id=str(tenant.id),
            checkout_session_id=session_id,
            billing_status=tenant.billing_status,
        )
        return True, "Platform billing is active."

    # Manual / fallback sync path without session_id
    if tenant.billing_customer_id:
        subs_res = await stripe.Subscription.list_async(
            customer=tenant.billing_customer_id,
            status="all",
            limit=10,
        )
        subs_dict = _as_dict(subs_res)
        subs_data = subs_dict.get("data")
        if not isinstance(subs_data, list):
            subs_data = getattr(subs_res, "data", []) or []

        for raw_sub in subs_data:
            sub_dict = _as_dict(raw_sub)
            sub_status = str(sub_dict.get("status") or "").strip().lower()
            if sub_status not in ("active", "trialing"):
                continue

            sub_meta = _as_dict(sub_dict.get("metadata"))
            meta_tenant_id = str(sub_meta.get("tenant_id") or "").strip()
            if meta_tenant_id and meta_tenant_id != str(tenant.id):
                continue

            sub_id = _extract_stripe_id(sub_dict.get("id"))
            changed = False
            if sub_id and tenant.billing_subscription_id != sub_id:
                tenant.billing_subscription_id = sub_id
                changed = True
            if tenant.billing_status != "ACTIVE":
                tenant.billing_status = "ACTIVE"
                changed = True
            if changed:
                tenant.updated_at = datetime.now(tz=timezone.utc)
                await db.commit()

            logger.info(
                "platform_billing_synced_from_subscription",
                tenant_id=str(tenant.id),
                billing_subscription_id=tenant.billing_subscription_id,
            )
            return True, "Platform billing synced from active Stripe subscription."

    list_kwargs: dict[str, Any] = {"limit": 20}
    if tenant.billing_customer_id:
        list_kwargs["customer"] = tenant.billing_customer_id

    sessions_res = await stripe.checkout.Session.list_async(**list_kwargs)
    sessions_dict = _as_dict(sessions_res)
    sessions_data = sessions_dict.get("data")
    if not isinstance(sessions_data, list):
        sessions_data = getattr(sessions_res, "data", []) or []

    for raw_sess in sessions_data:
        if extract_checkout_session_tenant_id(raw_sess) != tenant.id:
            continue
        fulfilled = await activate_platform_billing_from_session(
            db,
            tenant,
            raw_sess,
            require_complete_and_paid=True,
        )
        if fulfilled:
            logger.info(
                "platform_billing_synced_from_recent_checkout",
                tenant_id=str(tenant.id),
                checkout_session_id=_extract_stripe_field(raw_sess, "id"),
            )
            return True, "Platform billing synced from completed Checkout Session."

    return False, "No completed active platform subscription found in Stripe yet."
