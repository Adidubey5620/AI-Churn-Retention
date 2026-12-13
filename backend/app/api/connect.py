"""Stripe Connect OAuth endpoints (/api/connect/*) for Phase 5."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.config import settings
from app.database import get_db
from app.models.founder import FounderUser
from app.models.tenant import Tenant
from app.schemas.connect import ConnectDisconnectResponse, ConnectStartResponse
from app.services.connect import (
    DEFAULT_CONNECT_STATE_TTL_SECONDS,
    build_stripe_authorize_url,
    create_connect_state_token,
    deauthorize_connected_account,
    exchange_oauth_code,
    verify_connect_state_token,
)
from app.utils.clerk_auth import get_current_founder

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/connect", tags=["connect"])


def _build_billing_redirect_url(
    *,
    status_flag: Literal["success", "error"],
    reason: str | None = None,
) -> str:
    base = f"{settings.FRONTEND_APP_URL.strip().rstrip('/')}/dashboard/billing"
    params: dict[str, str] = {"connect": status_flag}
    if reason:
        params["reason"] = reason
    return f"{base}?{urlencode(params)}"


@router.get("/start", response_model=ConnectStartResponse)
async def start_stripe_connect(
    request: Request,
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
) -> ConnectStartResponse:
    """Return a signed Stripe Standard Connect OAuth authorize URL for the founder's tenant."""
    client_id = settings.STRIPE_CONNECT_CLIENT_ID.strip()
    if not client_id:
        logger.error("stripe_connect_client_id_missing")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe Connect is not configured.",
        )

    founder, tenant = founder_and_tenant
    redirect_uri = settings.STRIPE_CONNECT_REDIRECT_URI.strip() or str(
        request.url_for("stripe_connect_callback")
    )
    state = create_connect_state_token(
        tenant_id=tenant.id,
        founder_id=founder.id,
        ttl_seconds=DEFAULT_CONNECT_STATE_TTL_SECONDS,
    )
    authorize_url = build_stripe_authorize_url(
        client_id=client_id,
        redirect_uri=redirect_uri,
        state=state,
    )

    logger.info(
        "stripe_connect_oauth_started",
        tenant_id=str(tenant.id),
        founder_id=str(founder.id),
    )
    return ConnectStartResponse(
        authorize_url=authorize_url,
        expires_in_seconds=DEFAULT_CONNECT_STATE_TTL_SECONDS,
    )


@router.get("/callback", name="stripe_connect_callback")
async def stripe_connect_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Handle Stripe Connect OAuth callback and link acct_* to the verified Tenant."""
    if error:
        safe_reason = "access_denied" if error == "access_denied" else "oauth_error"
        logger.warning(
            "stripe_connect_callback_error",
            error_code=error,
            has_description=bool(error_description),
        )
        return RedirectResponse(
            url=_build_billing_redirect_url(status_flag="error", reason=safe_reason),
            status_code=status.HTTP_302_FOUND,
        )

    if not state or not code:
        logger.warning("stripe_connect_callback_missing_params")
        return RedirectResponse(
            url=_build_billing_redirect_url(status_flag="error", reason="invalid_state"),
            status_code=status.HTTP_302_FOUND,
        )

    try:
        tenant_id, founder_id = verify_connect_state_token(state)
    except ValueError as exc:
        logger.warning("stripe_connect_invalid_state", error=str(exc))
        return RedirectResponse(
            url=_build_billing_redirect_url(status_flag="error", reason="invalid_state"),
            status_code=status.HTTP_302_FOUND,
        )

    tenant_result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = tenant_result.scalar_one_or_none()
    if tenant is None:
        logger.warning("stripe_connect_tenant_not_found", tenant_id=str(tenant_id))
        return RedirectResponse(
            url=_build_billing_redirect_url(
                status_flag="error", reason="tenant_not_found"
            ),
            status_code=status.HTTP_302_FOUND,
        )

    try:
        stripe_account_id = await exchange_oauth_code(code)
    except Exception as exc:
        logger.warning(
            "stripe_connect_exchange_failed",
            tenant_id=str(tenant.id),
            error=str(exc),
        )
        return RedirectResponse(
            url=_build_billing_redirect_url(
                status_flag="error", reason="exchange_failed"
            ),
            status_code=status.HTTP_302_FOUND,
        )

    conflict_result = await db.execute(
        select(Tenant).where(
            Tenant.stripe_account_id == stripe_account_id,
            Tenant.id != tenant.id,
        )
    )
    if conflict_result.scalar_one_or_none() is not None:
        logger.warning(
            "stripe_connect_account_conflict",
            tenant_id=str(tenant.id),
            stripe_account_id=stripe_account_id,
        )
        return RedirectResponse(
            url=_build_billing_redirect_url(
                status_flag="error", reason="account_already_linked"
            ),
            status_code=status.HTTP_302_FOUND,
        )

    tenant.stripe_account_id = stripe_account_id
    tenant.stripe_connect_status = "CONNECTED"

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        logger.warning(
            "stripe_connect_account_integrity_conflict",
            tenant_id=str(tenant.id),
            stripe_account_id=stripe_account_id,
        )
        return RedirectResponse(
            url=_build_billing_redirect_url(
                status_flag="error", reason="account_already_linked"
            ),
            status_code=status.HTTP_302_FOUND,
        )

    logger.info(
        "stripe_connect_linked",
        tenant_id=str(tenant.id),
        founder_id=str(founder_id),
        stripe_account_id=stripe_account_id,
    )
    return RedirectResponse(
        url=_build_billing_redirect_url(status_flag="success"),
        status_code=status.HTTP_302_FOUND,
    )


@router.post("/disconnect", response_model=ConnectDisconnectResponse)
async def disconnect_stripe_connect(
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> ConnectDisconnectResponse:
    """Disconnect a tenant's Stripe Connect account (best-effort Stripe deauthorize)."""
    founder, tenant = founder_and_tenant
    previous_account_id = tenant.stripe_account_id

    if previous_account_id and settings.STRIPE_CONNECT_CLIENT_ID.strip():
        await deauthorize_connected_account(previous_account_id)

    tenant.stripe_account_id = None
    tenant.stripe_connect_status = "DISCONNECTED"
    await db.commit()

    logger.info(
        "stripe_connect_disconnected",
        tenant_id=str(tenant.id),
        founder_id=str(founder.id),
        previous_stripe_account_id=previous_account_id,
    )
    return ConnectDisconnectResponse()
