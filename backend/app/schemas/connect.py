"""Pydantic v2 response schemas for Stripe Connect OAuth (Phase 5 Step 5.3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ConnectStartResponse(BaseModel):
    """Response returned by GET /api/connect/start with signed Stripe authorize URL."""

    model_config = ConfigDict(strict=True, frozen=True)

    authorize_url: str
    expires_in_seconds: int


class ConnectDisconnectResponse(BaseModel):
    """Response returned by POST /api/connect/disconnect."""

    model_config = ConfigDict(strict=True, frozen=True)

    stripe_connect_status: Literal["DISCONNECTED"] = "DISCONNECTED"
    stripe_account_id: None = None
