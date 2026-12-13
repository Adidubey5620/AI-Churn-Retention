"""Pydantic v2 response schemas for Stripe webhook endpoints (Phase 4C)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class WebhookAckResponse(BaseModel):
    """Strict acknowledgement payload returned by POST /api/webhook/stripe."""

    model_config = ConfigDict(strict=True, frozen=True)

    received: bool = True
    event_id: str
    event_type: str
    action_taken: Literal[
        "recorded",
        "deferred_zero_invoice",
        "duplicate_ignored",
        "marked_churned",
        "billing_updated",
        "connect_disconnected",
        "ignored",
    ]
    duplicate: bool = False
    commission_due_cents: int | None = None
