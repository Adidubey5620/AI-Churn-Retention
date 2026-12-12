"""Webhook API route — Stripe webhook signature verification & commission ledger."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
import stripe
import structlog

from app.config import settings
from app.database import get_db
from app.schemas.webhook import WebhookAckResponse
from app.services.commission import (
    process_invoice_payment_succeeded,
    process_subscription_deleted,
)

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/webhook", tags=["webhook"])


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


@router.post("/stripe", response_model=WebhookAckResponse)
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: AsyncSession = Depends(get_db),
) -> WebhookAckResponse:
    """Verify raw Stripe webhook signature and record 10% saved commission ledger entries."""
    if not settings.STRIPE_WEBHOOK_SECRET:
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

    try:
        event = stripe.Webhook.construct_event(
            payload=payload,
            sig_header=stripe_signature,
            secret=settings.STRIPE_WEBHOOK_SECRET,
        )
    except (ValueError, stripe.SignatureVerificationError) as exc:
        logger.warning("stripe_webhook_invalid_signature", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Stripe webhook signature",
        ) from exc

    event_dict = _normalize_stripe_payload(event)
    event_id = str(_get_field(event_dict, "id", ""))
    event_type = str(_get_field(event_dict, "type", ""))
    data_section = _get_field(event_dict, "data", {}) or {}
    data_obj = _normalize_stripe_payload(_get_field(data_section, "object", {}) or {})

    logger.info(
        "stripe_webhook_verified",
        event_id=event_id,
        event_type=event_type,
    )

    if event_type == "invoice.payment_succeeded":
        action_taken, duplicate, commission_due_cents = (
            await process_invoice_payment_succeeded(
                db,
                event_id=event_id,
                invoice_obj=data_obj,
            )
        )
        return WebhookAckResponse(
            received=True,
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
        )
        return WebhookAckResponse(
            received=True,
            event_id=event_id,
            event_type=event_type,
            action_taken=action_taken,
            duplicate=False,
            commission_due_cents=None,
        )

    return WebhookAckResponse(
        received=True,
        event_id=event_id,
        event_type=event_type,
        action_taken="ignored",
        duplicate=False,
        commission_due_cents=None,
    )
