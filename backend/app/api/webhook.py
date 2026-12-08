"""Webhook API route — Stripe webhook event handling.

Phase 2 will implement full webhook processing.
Currently validates signatures and returns 200.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, Header, HTTPException, Request, status

from app.config import settings

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/webhook", tags=["webhook"])


@router.post("/stripe")
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(..., alias="stripe-signature"),
) -> dict[str, str]:
    """Receive and verify Stripe webhook events.

    Full event processing is implemented in Phase 2.
    """
    import stripe

    payload = await request.body()

    try:
        event = stripe.Webhook.construct_event(
            payload=payload,
            sig_header=stripe_signature,
            secret=settings.STRIPE_WEBHOOK_SECRET,
        )
    except stripe.errors.SignatureVerificationError as exc:
        logger.warning("stripe_webhook_invalid_signature", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Stripe webhook signature",
        ) from exc
    except Exception as exc:
        logger.error("stripe_webhook_parse_error", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload error",
        ) from exc

    logger.info(
        "stripe_webhook_received",
        event_type=event["type"],
        event_id=event["id"],
    )
    # Phase 2: route event["type"] to appropriate handler
    return {"received": "true"}
