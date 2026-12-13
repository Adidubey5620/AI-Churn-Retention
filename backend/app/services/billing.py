"""Platform Stripe billing service (Customer, Checkout, and Billing Portal).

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


def _extract_stripe_field(obj: Any, key: str) -> str:
    if isinstance(obj, Mapping):
        val = obj.get(key)
    else:
        val = getattr(obj, key, None)
    return str(val or "").strip()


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
        success_url=f"{base}/dashboard/billing?checkout=success",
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
