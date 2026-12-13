"""Webhook API route — Stripe webhook verification, Connect events, billing & commission ledger."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import stripe
import structlog

from app.config import settings
from app.database import get_db
from app.models.tenant import Tenant
from app.schemas.webhook import WebhookAckResponse
from app.services.commission import (
    _extract_id_or_str,
    process_invoice_payment_succeeded,
    process_subscription_deleted,
)

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/webhook", tags=["webhook"])

_STRIPE_BILLING_STATUS_MAP: dict[str, str] = {
    "active": "ACTIVE",
    "trialing": "ACTIVE",
    "past_due": "PAST_DUE",
    "unpaid": "PAST_DUE",
    "incomplete": "PAST_DUE",
    "canceled": "CANCELLED",
    "incomplete_expired": "CANCELLED",
}


def _normalize_stripe_payload(obj: Any) -> Any:
    if hasattr(obj, "to_dict_recursive"):
        return obj.to_dict_recursive()
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    return obj


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    normalized = _normalize_stripe_payload(obj)
    if isinstance(normalized, Mapping):
        return normalized.get(key, default)
    return getattr(normalized, key, default)


def _ack(
    *,
    event_id: str,
    event_type: str,
    action_taken: Any = "ignored",
    duplicate: bool = False,
    commission_due_cents: int | None = None,
) -> WebhookAckResponse:
    return WebhookAckResponse(
        received=True,
        event_id=event_id,
        event_type=event_type,
        action_taken=action_taken,
        duplicate=duplicate,
        commission_due_cents=commission_due_cents,
    )


def _construct_verified_event(payload: bytes, stripe_signature: str) -> Any:
    secrets_to_try = [
        s
        for s in (
            settings.STRIPE_WEBHOOK_SECRET.strip(),
            settings.STRIPE_CONNECT_WEBHOOK_SECRET.strip(),
        )
        if s
    ]
    if not secrets_to_try:
        logger.error("stripe_webhook_secret_missing")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe webhook secret is not configured.",
        )

    last_exc: Exception | None = None
    for secret in secrets_to_try:
        try:
            return stripe.Webhook.construct_event(
                payload=payload,
                sig_header=stripe_signature,
                secret=secret,
            )
        except (ValueError, stripe.SignatureVerificationError) as exc:
            last_exc = exc

    logger.warning("stripe_webhook_invalid_signature", error=str(last_exc))
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Invalid Stripe webhook signature",
    ) from last_exc


async def _handle_connected_event(
    db: AsyncSession,
    *,
    event_id: str,
    event_type: str,
    event_account: str,
    data_obj: Any,
) -> WebhookAckResponse:
    tenant_res = await db.execute(
        select(Tenant).where(Tenant.stripe_account_id == event_account)
    )
    tenant = tenant_res.scalar_one_or_none()
    if tenant is None:
        logger.warning(
            "stripe_connect_webhook_unknown_account",
            event_id=event_id,
            event_type=event_type,
            stripe_account_id=event_account,
        )
        return _ack(event_id=event_id, event_type=event_type, action_taken="ignored")

    if event_type == "account.application.deauthorized":
        tenant.stripe_account_id = None
        tenant.stripe_connect_status = "DISCONNECTED"
        await db.commit()
        logger.info(
            "stripe_connect_deauthorized_webhook",
            event_id=event_id,
            tenant_id=str(tenant.id),
            stripe_account_id=event_account,
        )
        return _ack(
            event_id=event_id,
            event_type=event_type,
            action_taken="connect_disconnected",
        )

    if event_type == "invoice.payment_succeeded":
        action_taken, duplicate, commission_due_cents = (
            await process_invoice_payment_succeeded(
                db,
                event_id=event_id,
                invoice_obj=data_obj,
                tenant_id=tenant.id,
            )
        )
        return _ack(
            event_id=event_id,
            event_type=event_type,
            action_taken=action_taken,
            duplicate=duplicate,
            commission_due_cents=commission_due_cents,
        )

    if event_type == "customer.subscription.deleted":
        sub_id = str(_get_field(data_obj, "id", "") or "")
        action_taken = await process_subscription_deleted(
            db,
            subscription_id=sub_id,
            tenant_id=tenant.id,
        )
        return _ack(event_id=event_id, event_type=event_type, action_taken=action_taken)

    return _ack(event_id=event_id, event_type=event_type, action_taken="ignored")


async def _handle_checkout_completed(
    db: AsyncSession,
    *,
    event_id: str,
    event_type: str,
    data_obj: Any,
) -> WebhookAckResponse:
    metadata = _normalize_stripe_payload(_get_field(data_obj, "metadata", {}) or {})
    raw_tenant_id = metadata.get("tenant_id") if isinstance(metadata, Mapping) else None
    if not raw_tenant_id:
        raw_tenant_id = _get_field(data_obj, "client_reference_id")

    try:
        tenant_uuid = UUID(str(raw_tenant_id).strip())
    except (ValueError, TypeError, AttributeError):
        return _ack(event_id=event_id, event_type=event_type, action_taken="ignored")

    tenant_res = await db.execute(select(Tenant).where(Tenant.id == tenant_uuid))
    tenant = tenant_res.scalar_one_or_none()
    if tenant is None:
        return _ack(event_id=event_id, event_type=event_type, action_taken="ignored")

    customer_id = _extract_id_or_str(_get_field(data_obj, "customer"))
    subscription_id = _extract_id_or_str(_get_field(data_obj, "subscription"))
    if customer_id:
        tenant.billing_customer_id = customer_id
    if subscription_id:
        tenant.billing_subscription_id = subscription_id
    tenant.billing_status = "ACTIVE"
    await db.commit()

    logger.info(
        "platform_billing_activated",
        event_id=event_id,
        tenant_id=str(tenant.id),
        billing_customer_id=tenant.billing_customer_id,
        billing_subscription_id=tenant.billing_subscription_id,
    )
    return _ack(
        event_id=event_id,
        event_type=event_type,
        action_taken="billing_updated",
    )


async def _handle_platform_subscription_updated(
    db: AsyncSession,
    *,
    event_id: str,
    event_type: str,
    data_obj: Any,
) -> WebhookAckResponse:
    sub_id = str(_get_field(data_obj, "id", "") or "").strip()
    customer_id = _extract_id_or_str(_get_field(data_obj, "customer"))
    raw_status = str(_get_field(data_obj, "status", "") or "").strip().lower()
    mapped_status = _STRIPE_BILLING_STATUS_MAP.get(raw_status)
    if not mapped_status:
        return _ack(event_id=event_id, event_type=event_type, action_taken="ignored")

    tenant: Tenant | None = None
    if sub_id:
        sub_res = await db.execute(
            select(Tenant).where(Tenant.billing_subscription_id == sub_id)
        )
        tenant = sub_res.scalar_one_or_none()

    if tenant is None and customer_id:
        cust_res = await db.execute(
            select(Tenant).where(Tenant.billing_customer_id == customer_id)
        )
        for candidate in cust_res.scalars().all():
            if not candidate.billing_subscription_id:
                tenant = candidate
                break

    if tenant is None:
        return _ack(event_id=event_id, event_type=event_type, action_taken="ignored")

    if sub_id:
        tenant.billing_subscription_id = sub_id
    tenant.billing_status = mapped_status
    await db.commit()

    logger.info(
        "platform_billing_updated",
        event_id=event_id,
        tenant_id=str(tenant.id),
        billing_subscription_id=tenant.billing_subscription_id,
        billing_status=mapped_status,
    )
    return _ack(
        event_id=event_id,
        event_type=event_type,
        action_taken="billing_updated",
    )


@router.post("/stripe", response_model=WebhookAckResponse)
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: AsyncSession = Depends(get_db),
) -> WebhookAckResponse:
    """Verify raw Stripe webhook signature and route Connect, billing, and commission events."""
    if not (
        settings.STRIPE_WEBHOOK_SECRET.strip()
        or settings.STRIPE_CONNECT_WEBHOOK_SECRET.strip()
    ):
        logger.error("stripe_webhook_secret_missing")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe webhook secret is not configured.",
        )

    if not stripe_signature:
        logger.warning("stripe_webhook_missing_signature")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing Stripe-Signature header",
        )

    payload = await request.body()
    event = _construct_verified_event(payload, stripe_signature)

    event_dict = _normalize_stripe_payload(event)
    event_id = str(_get_field(event_dict, "id", ""))
    event_type = str(_get_field(event_dict, "type", ""))
    event_account = _extract_id_or_str(_get_field(event_dict, "account"))
    data_section = _get_field(event_dict, "data", {}) or {}
    data_obj = _normalize_stripe_payload(_get_field(data_section, "object", {}) or {})

    logger.info(
        "stripe_webhook_verified",
        event_id=event_id,
        event_type=event_type,
        event_account=event_account,
    )

    if event_account is not None:
        return await _handle_connected_event(
            db,
            event_id=event_id,
            event_type=event_type,
            event_account=event_account,
            data_obj=data_obj,
        )

    if event_type == "checkout.session.completed":
        return await _handle_checkout_completed(
            db,
            event_id=event_id,
            event_type=event_type,
            data_obj=data_obj,
        )

    if event_type == "customer.subscription.updated":
        return await _handle_platform_subscription_updated(
            db,
            event_id=event_id,
            event_type=event_type,
            data_obj=data_obj,
        )

    if event_type == "customer.subscription.deleted":
        sub_id = str(_get_field(data_obj, "id", "") or "").strip()
        if sub_id:
            billing_res = await db.execute(
                select(Tenant).where(Tenant.billing_subscription_id == sub_id)
            )
            billing_tenant = billing_res.scalar_one_or_none()
            if billing_tenant is not None:
                billing_tenant.billing_status = "CANCELLED"
                await db.commit()
                logger.info(
                    "platform_billing_cancelled",
                    event_id=event_id,
                    tenant_id=str(billing_tenant.id),
                    billing_subscription_id=sub_id,
                )
                return _ack(
                    event_id=event_id,
                    event_type=event_type,
                    action_taken="billing_updated",
                )

        action_taken = await process_subscription_deleted(
            db,
            subscription_id=sub_id,
        )
        return _ack(event_id=event_id, event_type=event_type, action_taken=action_taken)

    if event_type == "invoice.payment_succeeded":
        action_taken, duplicate, commission_due_cents = (
            await process_invoice_payment_succeeded(
                db,
                event_id=event_id,
                invoice_obj=data_obj,
            )
        )
        return _ack(
            event_id=event_id,
            event_type=event_type,
            action_taken=action_taken,
            duplicate=duplicate,
            commission_due_cents=commission_due_cents,
        )

    return _ack(event_id=event_id, event_type=event_type, action_taken="ignored")
