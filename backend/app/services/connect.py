"""Stripe Connect OAuth state token and Stripe OAuth exchange service (Phase 5)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import secrets
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import jwt
import stripe
import structlog

from app.config import settings

logger = structlog.get_logger(__name__)

CONNECT_OAUTH_PURPOSE = "stripe_connect_oauth"
DEFAULT_CONNECT_STATE_TTL_SECONDS = 600


class ConnectOAuthError(Exception):
    """Raised when Stripe Connect OAuth token exchange fails or returns invalid data."""


def create_connect_state_token(
    tenant_id: UUID,
    founder_id: UUID,
    ttl_seconds: int = DEFAULT_CONNECT_STATE_TTL_SECONDS,
) -> str:
    """Create a short-lived HS256 JWT OAuth state bound to tenant_id and founder_id."""
    now = datetime.now(tz=timezone.utc)
    payload = {
        "tenant_id": str(tenant_id),
        "founder_id": str(founder_id),
        "purpose": CONNECT_OAUTH_PURPOSE,
        "jti": secrets.token_urlsafe(16),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    return jwt.encode(payload, settings.SESSION_SECRET, algorithm="HS256")


def verify_connect_state_token(state: str) -> tuple[UUID, UUID]:
    """Verify signed Connect OAuth state JWT and return (tenant_id, founder_id)."""
    try:
        payload = jwt.decode(
            state,
            settings.SESSION_SECRET,
            algorithms=["HS256"],
            options={
                "require": ["exp", "tenant_id", "founder_id", "purpose"],
                "verify_exp": True,
            },
        )
    except jwt.InvalidTokenError as exc:
        raise ValueError("Invalid or expired Connect OAuth state") from exc

    if payload.get("purpose") != CONNECT_OAUTH_PURPOSE:
        raise ValueError("Invalid Connect OAuth state purpose")

    try:
        tenant_uuid = UUID(str(payload["tenant_id"]))
        founder_uuid = UUID(str(payload["founder_id"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError("Invalid tenant/founder identifiers in Connect state") from exc

    return tenant_uuid, founder_uuid


def build_stripe_authorize_url(
    client_id: str,
    redirect_uri: str,
    state: str,
) -> str:
    """Construct Stripe Standard Connect OAuth authorization URL."""
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "scope": "read_write",
            "state": state,
            "redirect_uri": redirect_uri,
        }
    )
    return f"https://connect.stripe.com/oauth/authorize?{query}"


def _extract_stripe_user_id(oauth_resp: Any) -> str | None:
    if hasattr(oauth_resp, "to_dict"):
        data = oauth_resp.to_dict()
        raw = data.get("stripe_user_id") if isinstance(data, Mapping) else None
    elif isinstance(oauth_resp, Mapping):
        raw = oauth_resp.get("stripe_user_id")
    else:
        raw = getattr(oauth_resp, "stripe_user_id", None)

    if isinstance(raw, str):
        cleaned = raw.strip()
        return cleaned or None
    return None


async def exchange_oauth_code(code: str) -> str:
    """Exchange a Stripe Connect OAuth authorization code for a connected acct_* ID."""
    response = await asyncio.to_thread(
        stripe.OAuth.token,
        api_key=settings.STRIPE_SECRET_KEY,
        grant_type="authorization_code",
        code=code,
    )
    stripe_user_id = _extract_stripe_user_id(response)
    if not stripe_user_id:
        raise ConnectOAuthError("Stripe OAuth response did not include stripe_user_id")
    return stripe_user_id


async def deauthorize_connected_account(stripe_account_id: str) -> None:
    """Best-effort deauthorization of a connected Stripe account."""
    client_id = settings.STRIPE_CONNECT_CLIENT_ID.strip()
    if not client_id or not stripe_account_id:
        return
    try:
        await asyncio.to_thread(
            stripe.OAuth.deauthorize,
            api_key=settings.STRIPE_SECRET_KEY,
            client_id=client_id,
            stripe_user_id=stripe_account_id,
        )
    except Exception as exc:
        logger.warning(
            "stripe_connect_deauthorize_failed",
            stripe_account_id=stripe_account_id,
            error=str(exc),
        )
