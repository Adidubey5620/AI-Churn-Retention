"""Founder Portal API routes — settings, offer policy CRUD, and API key rotation."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.database import get_db
from app.models.founder import FounderUser
from app.models.tenant import Tenant
from app.schemas.policy import TenantOfferPolicy, TrialExtensionPolicy
from app.schemas.portal import (
    ApiKeyRotateResponse,
    PortalTenantResponse,
    PortalTenantUpdateRequest,
)
from app.utils.clerk_auth import get_current_founder
from app.utils.security import generate_tenant_api_key

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/portal", tags=["portal"])


def _parse_tenant_policy(tenant: Tenant) -> TenantOfferPolicy:
    try:
        return TenantOfferPolicy.from_tenant(tenant)
    except Exception:
        return TenantOfferPolicy()


def _serialize_tenant(tenant: Tenant) -> PortalTenantResponse:
    now = datetime.now(tz=timezone.utc)
    created_at = tenant.created_at or now
    updated_at = tenant.updated_at or created_at
    price_usd = (
        float(tenant.lite_plan_price_usd)
        if tenant.lite_plan_price_usd is not None
        else None
    )
    return PortalTenantResponse(
        id=tenant.id,
        company_name=tenant.company_name,
        api_key_prefix=tenant.api_key_prefix,
        allowed_origins=list(tenant.allowed_origins or []),
        lite_price_id=tenant.lite_price_id,
        lite_plan_name=tenant.lite_plan_name,
        lite_plan_price_usd=price_usd,
        onboarding_url=tenant.onboarding_url,
        max_trial_extension_days=int(tenant.max_trial_extension_days),
        offer_policy=_parse_tenant_policy(tenant),
        stripe_account_id=tenant.stripe_account_id,
        stripe_connect_status=tenant.stripe_connect_status,
        billing_status=tenant.billing_status,
        created_at=created_at,
        updated_at=updated_at,
    )


@router.get("/tenant", response_model=PortalTenantResponse)
async def get_portal_tenant(
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
) -> PortalTenantResponse:
    """Return the authenticated founder's tenant configuration and policy."""
    _, tenant = founder_and_tenant
    return _serialize_tenant(tenant)


@router.patch("/tenant", response_model=PortalTenantResponse)
async def update_portal_tenant(
    body: PortalTenantUpdateRequest,
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> PortalTenantResponse:
    """Partially update tenant settings, allowed origins, Lite plan, or offer policy."""
    founder, tenant = founder_and_tenant
    fields_set = body.model_fields_set
    current_policy = _parse_tenant_policy(tenant)

    if "company_name" in fields_set and body.company_name is not None:
        tenant.company_name = body.company_name
    if "allowed_origins" in fields_set and body.allowed_origins is not None:
        tenant.allowed_origins = list(body.allowed_origins)
    if "lite_price_id" in fields_set:
        tenant.lite_price_id = body.lite_price_id
    if "lite_plan_name" in fields_set:
        tenant.lite_plan_name = body.lite_plan_name
    if "lite_plan_price_usd" in fields_set:
        tenant.lite_plan_price_usd = (
            Decimal(str(body.lite_plan_price_usd))
            if body.lite_plan_price_usd is not None
            else None
        )
    if "onboarding_url" in fields_set:
        tenant.onboarding_url = body.onboarding_url

    resolved_policy = current_policy
    if "offer_policy" in fields_set and body.offer_policy is not None:
        resolved_policy = body.offer_policy
        if "max_trial_extension_days" not in fields_set:
            tenant.max_trial_extension_days = resolved_policy.trial_extension.max_days
        elif body.max_trial_extension_days is not None:
            tenant.max_trial_extension_days = body.max_trial_extension_days
            te = resolved_policy.trial_extension
            if te.max_days != 0 and te.max_days > body.max_trial_extension_days:
                synced_min = min(te.min_days, body.max_trial_extension_days)
                resolved_policy = resolved_policy.model_copy(
                    update={
                        "trial_extension": TrialExtensionPolicy(
                            min_days=synced_min,
                            max_days=body.max_trial_extension_days,
                        )
                    }
                )
    elif "max_trial_extension_days" in fields_set and body.max_trial_extension_days is not None:
        tenant.max_trial_extension_days = body.max_trial_extension_days
        synced_min = min(current_policy.trial_extension.min_days, body.max_trial_extension_days)
        resolved_policy = current_policy.model_copy(
            update={
                "trial_extension": TrialExtensionPolicy(
                    min_days=synced_min,
                    max_days=body.max_trial_extension_days,
                )
            }
        )

    tenant.offer_policy = resolved_policy.model_dump(mode="json")
    tenant.updated_at = datetime.now(tz=timezone.utc)
    await db.commit()

    logger.info(
        "portal_tenant_updated",
        tenant_id=str(tenant.id),
        founder_id=str(founder.id),
        updated_fields=sorted(fields_set),
    )
    return _serialize_tenant(tenant)


@router.post("/api-key/rotate", response_model=ApiKeyRotateResponse)
async def rotate_portal_api_key(
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> ApiKeyRotateResponse:
    """Rotate the tenant's embed X-Api-Key and return the new plaintext key once."""
    founder, tenant = founder_and_tenant
    plaintext_key, key_prefix, key_hash = generate_tenant_api_key()
    now = datetime.now(tz=timezone.utc)

    tenant.api_key_hash = key_hash
    tenant.api_key_prefix = key_prefix
    tenant.updated_at = now
    await db.commit()

    logger.info(
        "portal_api_key_rotated",
        tenant_id=str(tenant.id),
        founder_id=str(founder.id),
        api_key_prefix=key_prefix,
    )
    return ApiKeyRotateResponse(
        api_key=plaintext_key,
        api_key_prefix=key_prefix,
        rotated_at=now,
    )
