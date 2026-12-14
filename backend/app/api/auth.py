"""Founder authentication and atomic workspace provisioning routes (/api/auth/*)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.config import settings
from app.database import get_db
from app.models.founder import FounderUser
from app.models.tenant import Tenant
from app.schemas.auth import (
    AuthMeResponse,
    FounderSummary,
    TenantAuthSummary,
    WorkspaceCreateRequest,
    WorkspaceCreateResponse,
)
from app.schemas.policy import TenantOfferPolicy
from app.utils.clerk_auth import ClerkClaims, get_current_clerk_claims
from app.utils.rate_limit import limiter
from app.utils.security import generate_tenant_api_key, generate_tenant_signing_secret

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


def _build_founder_summary(founder: FounderUser) -> FounderSummary:
    return FounderSummary(
        id=founder.id,
        clerk_user_id=founder.clerk_user_id,
        email=founder.email,
        full_name=founder.full_name,
        role=founder.role,
    )


def _build_tenant_summary(tenant: Tenant) -> TenantAuthSummary:
    return TenantAuthSummary(
        id=tenant.id,
        company_name=tenant.company_name,
        api_key_prefix=tenant.api_key_prefix,
        signing_secret_prefix=tenant.signing_secret_prefix,
        require_signed_customer_tokens=(
            True
            if tenant.require_signed_customer_tokens is None
            else bool(tenant.require_signed_customer_tokens)
        ),
        allowed_origins=list(tenant.allowed_origins or []),
        stripe_connect_status=tenant.stripe_connect_status,
        billing_status=tenant.billing_status,
    )


@router.get("/me", response_model=AuthMeResponse)
async def get_auth_me(
    claims: ClerkClaims = Depends(get_current_clerk_claims),
    db: AsyncSession = Depends(get_db),
) -> AuthMeResponse:
    """Return provisioning status and founder/tenant summaries for the Clerk session."""
    founder_result = await db.execute(
        select(FounderUser).where(FounderUser.clerk_user_id == claims.clerk_user_id)
    )
    founder = founder_result.scalar_one_or_none()
    if founder is None:
        return AuthMeResponse(
            provisioned=False,
            clerk_user_id=claims.clerk_user_id,
        )

    tenant_result = await db.execute(
        select(Tenant).where(Tenant.id == founder.tenant_id)
    )
    tenant = tenant_result.scalar_one_or_none()
    if tenant is None:
        return AuthMeResponse(
            provisioned=False,
            clerk_user_id=claims.clerk_user_id,
        )

    return AuthMeResponse(
        provisioned=True,
        clerk_user_id=claims.clerk_user_id,
        founder=_build_founder_summary(founder),
        tenant=_build_tenant_summary(tenant),
    )


@router.post(
    "/workspace",
    response_model=WorkspaceCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit(lambda: settings.WORKSPACE_RATE_LIMIT)
async def create_workspace(
    request: Request,
    body: WorkspaceCreateRequest,
    claims: ClerkClaims = Depends(get_current_clerk_claims),
    db: AsyncSession = Depends(get_db),
) -> WorkspaceCreateResponse:
    """Atomically provision Tenant + FounderUser + initial one-time API key."""
    existing_result = await db.execute(
        select(FounderUser).where(FounderUser.clerk_user_id == claims.clerk_user_id)
    )
    if existing_result.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workspace is already provisioned for this user.",
        )

    plaintext_key, key_prefix, key_hash = generate_tenant_api_key()
    plaintext_signing_secret, signing_secret_prefix, signing_secret_encrypted = (
        generate_tenant_signing_secret()
    )
    allowed_origins = [body.allowed_origin] if body.allowed_origin else []

    tenant = Tenant(
        company_name=body.company_name,
        api_key_hash=key_hash,
        api_key_prefix=key_prefix,
        signing_secret_encrypted=signing_secret_encrypted,
        signing_secret_prefix=signing_secret_prefix,
        require_signed_customer_tokens=True,
        allowed_origins=allowed_origins,
        offer_policy=TenantOfferPolicy().model_dump(mode="json"),
    )
    db.add(tenant)
    await db.flush()

    founder = FounderUser(
        tenant_id=tenant.id,
        clerk_user_id=claims.clerk_user_id,
        email=body.email,
        full_name=body.full_name,
        role="OWNER",
    )
    db.add(founder)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        logger.warning(
            "workspace_provision_conflict",
            clerk_user_id=claims.clerk_user_id,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workspace is already provisioned for this user.",
        ) from exc

    await db.refresh(tenant)
    await db.refresh(founder)

    logger.info(
        "workspace_provisioned",
        tenant_id=str(tenant.id),
        founder_id=str(founder.id),
        clerk_user_id=claims.clerk_user_id,
        api_key_prefix=key_prefix,
        signing_secret_prefix=signing_secret_prefix,
    )

    return WorkspaceCreateResponse(
        provisioned=True,
        founder=_build_founder_summary(founder),
        tenant=_build_tenant_summary(tenant),
        api_key=plaintext_key,
        signing_secret=plaintext_signing_secret,
    )
