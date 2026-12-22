"""Founder Portal API routes — settings, offer policy CRUD, and API key rotation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
import stripe
import structlog

from app.config import settings
from app.database import get_db
from app.models.commission import CommissionLedger, SavedAttribution
from app.models.founder import FounderUser
from app.models.session import ChurnSession
from app.models.tenant import Tenant
from app.schemas.intent import ChurnIntent, ChurnReason
from app.schemas.policy import TenantOfferPolicy, TrialExtensionPolicy
from app.schemas.portal import (
    ApiKeyRotateResponse,
    AttributionItem,
    BillingCheckoutResponse,
    BillingPortalResponse,
    BillingSyncRequest,
    BillingSyncResponse,
    CommissionLedgerItem,
    InstallDiagnosticError,
    LedgerSummary,
    OnboardingChecklist,
    PortalInstallStatusResponse,
    PortalLedgerResponse,
    PortalOverviewResponse,
    PortalPreviewChatRequest,
    PortalPreviewChatResponse,
    PortalPreviewStartRequest,
    PortalPreviewStartResponse,
    PortalTenantResponse,
    PortalTenantUpdateRequest,
    PreviewCustomerContext,
    RecentSessionItem,
    SigningSecretRotateResponse,
)
from app.services.billing import (
    BillingSyncForbiddenError,
    create_platform_billing_portal_session,
    create_platform_checkout_session,
    ensure_platform_customer,
    sync_platform_billing_for_tenant,
)
from app.services.gemini import (
    GeminiFallbackError,
    _parse_classification,
    call_gemini,
    route_policy_offers,
)
from app.services.telemetry import build_opening_message, build_telemetry_context
from app.utils.clerk_auth import get_current_founder
from app.utils.security import generate_tenant_api_key, generate_tenant_signing_secret

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/portal", tags=["portal"])

SAVED_OUTCOMES: tuple[str, ...] = (
    "PAUSED",
    "DISCOUNTED",
    "DOWNGRADED",
    "TRIAL_EXTENDED",
)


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
        signing_secret_prefix=tenant.signing_secret_prefix,
        require_signed_customer_tokens=(
            True
            if tenant.require_signed_customer_tokens is None
            else bool(tenant.require_signed_customer_tokens)
        ),
        allowed_origins=list(tenant.allowed_origins or []),
        lite_price_id=tenant.lite_price_id,
        lite_plan_name=tenant.lite_plan_name,
        lite_plan_price_usd=price_usd,
        onboarding_url=tenant.onboarding_url,
        max_trial_extension_days=(
            21
            if tenant.max_trial_extension_days is None
            else int(tenant.max_trial_extension_days)
        ),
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
    if (
        "require_signed_customer_tokens" in fields_set
        and body.require_signed_customer_tokens is not None
    ):
        tenant.require_signed_customer_tokens = body.require_signed_customer_tokens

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


@router.post("/signing-secret/rotate", response_model=SigningSecretRotateResponse)
async def rotate_portal_signing_secret(
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> SigningSecretRotateResponse:
    """Rotate the tenant's HMAC customer token signing secret and return plaintext once."""
    founder, tenant = founder_and_tenant
    plaintext_secret, secret_prefix, encrypted_secret = generate_tenant_signing_secret()
    now = datetime.now(tz=timezone.utc)

    tenant.signing_secret_encrypted = encrypted_secret
    tenant.signing_secret_prefix = secret_prefix
    tenant.updated_at = now
    await db.commit()

    logger.info(
        "portal_signing_secret_rotated",
        tenant_id=str(tenant.id),
        founder_id=str(founder.id),
        signing_secret_prefix=secret_prefix,
    )
    return SigningSecretRotateResponse(
        signing_secret=plaintext_secret,
        signing_secret_prefix=secret_prefix,
        rotated_at=now,
    )


@router.post("/billing/checkout", response_model=BillingCheckoutResponse)
async def create_portal_billing_checkout(
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> BillingCheckoutResponse:
    """Create a platform Stripe Checkout Session for the founder's workspace."""
    founder, tenant = founder_and_tenant
    price_id = settings.STRIPE_PLATFORM_PRICE_ID.strip()
    if not price_id or not settings.STRIPE_SECRET_KEY.strip():
        logger.error("platform_billing_not_configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Platform billing is not configured.",
        )

    if tenant.billing_status == "ACTIVE" and tenant.billing_subscription_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Active platform subscription already exists. Manage it via the billing portal.",
        )

    try:
        customer_id = await ensure_platform_customer(db, tenant, founder.email)
        session_id, checkout_url = await create_platform_checkout_session(
            customer_id=customer_id,
            tenant_id=tenant.id,
            price_id=price_id,
            frontend_app_url=settings.FRONTEND_APP_URL,
        )
    except stripe.StripeError as exc:
        logger.error(
            "platform_billing_checkout_failed",
            tenant_id=str(tenant.id),
            error=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to create Stripe Checkout session.",
        ) from exc

    logger.info(
        "platform_billing_checkout_created",
        tenant_id=str(tenant.id),
        founder_id=str(founder.id),
        checkout_session_id=session_id,
    )
    return BillingCheckoutResponse(checkout_url=checkout_url, session_id=session_id)


@router.post("/billing/portal", response_model=BillingPortalResponse)
async def create_portal_billing_portal(
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
) -> BillingPortalResponse:
    """Create a platform Stripe Billing Portal Session for the founder's workspace."""
    founder, tenant = founder_and_tenant
    if not settings.STRIPE_SECRET_KEY.strip():
        logger.error("platform_billing_not_configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Platform billing is not configured.",
        )

    if not tenant.billing_customer_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No platform billing account found. Start a subscription first.",
        )

    try:
        portal_url = await create_platform_billing_portal_session(
            customer_id=tenant.billing_customer_id,
            frontend_app_url=settings.FRONTEND_APP_URL,
        )
    except stripe.StripeError as exc:
        logger.error(
            "platform_billing_portal_failed",
            tenant_id=str(tenant.id),
            error=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to create Stripe Billing Portal session.",
        ) from exc

    logger.info(
        "platform_billing_portal_created",
        tenant_id=str(tenant.id),
        founder_id=str(founder.id),
    )
    return BillingPortalResponse(portal_url=portal_url)


@router.post("/billing/sync", response_model=BillingSyncResponse)
async def sync_portal_billing(
    body: BillingSyncRequest | None = Body(default=None),
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> BillingSyncResponse:
    """Verify and synchronize the workspace's platform billing status directly from Stripe."""
    _, tenant = founder_and_tenant
    if not settings.STRIPE_SECRET_KEY.strip():
        logger.error("platform_billing_not_configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Platform billing is not configured.",
        )

    requested_session_id = body.session_id if body is not None else None
    try:
        synced, detail = await sync_platform_billing_for_tenant(
            db,
            tenant,
            session_id=requested_session_id,
        )
    except BillingSyncForbiddenError as exc:
        logger.warning(
            "platform_billing_sync_forbidden",
            tenant_id=str(tenant.id),
            checkout_session_id=requested_session_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except stripe.InvalidRequestError as exc:
        if getattr(exc, "http_status", None) == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Stripe Checkout session was not found.",
            ) from exc
        logger.error(
            "platform_billing_sync_invalid_request",
            tenant_id=str(tenant.id),
            error=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to verify Stripe Checkout session.",
        ) from exc
    except stripe.StripeError as exc:
        logger.error(
            "platform_billing_sync_failed",
            tenant_id=str(tenant.id),
            error=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to sync billing status from Stripe.",
        ) from exc

    return BillingSyncResponse(
        synced=synced,
        billing_status=tenant.billing_status,
        billing_customer_id=tenant.billing_customer_id,
        billing_subscription_id=tenant.billing_subscription_id,
        detail=detail,
    )


@router.get("/overview", response_model=PortalOverviewResponse)
async def get_portal_overview(
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> PortalOverviewResponse:
    """Return tenant-scoped retention KPIs, onboarding status, and recent sessions."""
    _, tenant = founder_and_tenant

    session_stats_stmt = select(
        func.count(ChurnSession.id),
        func.count(case((ChurnSession.status == "COMPLETED", 1))),
        func.count(case((ChurnSession.outcome.in_(SAVED_OUTCOMES), 1))),
        func.count(case((ChurnSession.outcome == "CANCELLED", 1))),
    ).where(ChurnSession.tenant_id == tenant.id)
    stats_row = (await db.execute(session_stats_stmt)).one()
    total_sessions = int(stats_row[0] or 0)
    completed_sessions = int(stats_row[1] or 0)
    saved_sessions = int(stats_row[2] or 0)
    cancelled_sessions = int(stats_row[3] or 0)

    denom = saved_sessions + cancelled_sessions
    save_rate_percent = (
        round((saved_sessions / denom) * 100.0, 1) if denom > 0 else 0.0
    )

    active_attr_stmt = select(func.count(SavedAttribution.id)).where(
        SavedAttribution.tenant_id == tenant.id,
        SavedAttribution.status == "ACTIVE",
    )
    active_attributions = int((await db.execute(active_attr_stmt)).scalar() or 0)

    ledger_sum_stmt = select(
        func.coalesce(func.sum(CommissionLedger.invoice_paid_cents), 0),
        func.coalesce(func.sum(CommissionLedger.commission_due_cents), 0),
    ).where(CommissionLedger.tenant_id == tenant.id)
    ledger_row = (await db.execute(ledger_sum_stmt)).one()
    total_retained_revenue_cents = int(ledger_row[0] or 0)
    total_commission_due_cents = int(ledger_row[1] or 0)

    recent_stmt = (
        select(ChurnSession)
        .where(ChurnSession.tenant_id == tenant.id)
        .order_by(ChurnSession.created_at.desc())
        .limit(10)
    )
    recent_rows = (await db.execute(recent_stmt)).scalars().all()
    now = datetime.now(tz=timezone.utc)
    recent_sessions = [
        RecentSessionItem(
            id=row.id,
            stripe_customer_id=row.stripe_customer_id,
            subscription_tier=row.subscription_tier,
            intent=row.intent,
            outcome=row.outcome,
            status=row.status,
            created_at=row.created_at or now,
        )
        for row in recent_rows
    ]

    onboarding = OnboardingChecklist(
        workspace_created=True,
        stripe_connected=tenant.stripe_connect_status == "CONNECTED",
        billing_active=tenant.billing_status == "ACTIVE",
        origin_configured=len(tenant.allowed_origins or []) > 0,
        first_session_seen=total_sessions > 0,
    )

    return PortalOverviewResponse(
        total_sessions=total_sessions,
        completed_sessions=completed_sessions,
        saved_sessions=saved_sessions,
        cancelled_sessions=cancelled_sessions,
        save_rate_percent=save_rate_percent,
        active_attributions=active_attributions,
        total_retained_revenue_cents=total_retained_revenue_cents,
        total_commission_due_cents=total_commission_due_cents,
        onboarding=onboarding,
        recent_sessions=recent_sessions,
    )


@router.get("/ledger", response_model=PortalLedgerResponse)
async def get_portal_ledger(
    limit: int = Query(default=50, ge=1, le=200),
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> PortalLedgerResponse:
    """Return tenant-scoped commission ledger summary, attributions, and paid entries."""
    _, tenant = founder_and_tenant

    ledger_sum_stmt = select(
        func.coalesce(func.sum(CommissionLedger.invoice_paid_cents), 0),
        func.coalesce(func.sum(CommissionLedger.commission_due_cents), 0),
    ).where(CommissionLedger.tenant_id == tenant.id)
    ledger_row = (await db.execute(ledger_sum_stmt)).one()
    total_invoice_paid_cents = int(ledger_row[0] or 0)
    total_commission_due_cents = int(ledger_row[1] or 0)

    attr_stats_stmt = select(
        func.count(case((SavedAttribution.status == "ACTIVE", 1))),
        func.count(case((SavedAttribution.status == "COMPLETED", 1))),
        func.count(case((SavedAttribution.status == "CHURNED", 1))),
    ).where(SavedAttribution.tenant_id == tenant.id)
    attr_row = (await db.execute(attr_stats_stmt)).one()
    active_count = int(attr_row[0] or 0)
    completed_count = int(attr_row[1] or 0)
    churned_count = int(attr_row[2] or 0)

    attr_rows_stmt = (
        select(SavedAttribution)
        .where(SavedAttribution.tenant_id == tenant.id)
        .order_by(SavedAttribution.created_at.desc())
        .limit(limit)
    )
    attr_rows = (await db.execute(attr_rows_stmt)).scalars().all()

    entry_rows_stmt = (
        select(CommissionLedger)
        .where(CommissionLedger.tenant_id == tenant.id)
        .order_by(CommissionLedger.created_at.desc())
        .limit(limit)
    )
    entry_rows = (await db.execute(entry_rows_stmt)).scalars().all()

    now = datetime.now(tz=timezone.utc)
    attributions = [
        AttributionItem(
            id=row.id,
            churn_session_id=row.churn_session_id,
            stripe_customer_id=row.stripe_customer_id,
            stripe_subscription_id=row.stripe_subscription_id,
            saved_outcome=row.saved_outcome,
            commission_rate_bps=int(row.commission_rate_bps),
            cycles_total=int(row.cycles_total),
            cycles_billed=int(row.cycles_billed),
            status=row.status,
            created_at=row.created_at or now,
        )
        for row in attr_rows
    ]
    entries = [
        CommissionLedgerItem(
            id=row.id,
            attribution_id=row.attribution_id,
            stripe_subscription_id=row.stripe_subscription_id,
            stripe_invoice_id=row.stripe_invoice_id,
            currency=row.currency,
            invoice_paid_cents=int(row.invoice_paid_cents),
            commission_rate_bps=int(row.commission_rate_bps),
            commission_due_cents=int(row.commission_due_cents),
            cycle_number=int(row.cycle_number),
            created_at=row.created_at or now,
        )
        for row in entry_rows
    ]

    summary = LedgerSummary(
        total_invoice_paid_cents=total_invoice_paid_cents,
        total_commission_due_cents=total_commission_due_cents,
        active_attributions_count=active_count,
        completed_attributions_count=completed_count,
        churned_attributions_count=churned_count,
    )
    return PortalLedgerResponse(
        summary=summary,
        attributions=attributions,
        entries=entries,
    )


_PREVIEW_SANDBOX_NOTICE = (
    "Sandbox preview — no Stripe mutations, production sessions, or install "
    "verification events were recorded."
)


def _resolve_preview_customer(
    body: PortalPreviewStartRequest | PortalPreviewChatRequest,
) -> PreviewCustomerContext:
    return PreviewCustomerContext(
        tier=body.tier or "Pro Plan",
        monthly_spend_usd=(
            float(body.monthly_spend_usd)
            if body.monthly_spend_usd is not None
            else 99.0
        ),
        days_inactive=body.days_inactive if body.days_inactive is not None else 2,
        subscription_status=body.subscription_status or "active",
    )


def _summarize_active_policy(
    tenant: Tenant,
    policy: TenantOfferPolicy,
) -> list[str]:
    effective = policy.effective_allowed_intents(
        has_lite_price=bool(tenant.lite_price_id)
    )
    summary: list[str] = []
    if ChurnIntent.OFFER_PAUSE in effective:
        summary.append(f"Pause enabled (up to {policy.pause.max_months} mo)")
    else:
        summary.append("Pause disabled")

    if ChurnIntent.OFFER_DISCOUNT in effective:
        summary.append(
            f"Discount enabled (up to {policy.discount.max_percent}% for "
            f"{policy.discount.max_months} mo; blocked if >14d inactive)"
        )
    else:
        summary.append("Discount disabled")

    if ChurnIntent.OFFER_DOWNSELL in effective:
        plan_label = tenant.lite_plan_name or "Lite Plan"
        summary.append(f"Lite downsell enabled ({plan_label})")
    else:
        summary.append("Lite downsell disabled")

    if ChurnIntent.OFFER_TRIAL_EXTENSION in effective:
        summary.append(
            f"Trial extension enabled ({policy.trial_extension.min_days}-"
            f"{policy.trial_extension.max_days} days)"
        )
    else:
        summary.append("Trial extension disabled")

    summary.append(
        "Alternative offer enabled"
        if policy.allow_alternative_offer
        else "Single primary offer only"
    )
    return summary


def _infer_preview_churn_reason(
    message: str,
    *,
    days_inactive: int,
    user_turns: int,
) -> ChurnReason:
    lower = message.lower()
    if any(k in lower for k in ("price", "expensive", "cost", "budget", "afford")):
        return ChurnReason.PRICE_OBJECTION
    if any(k in lower for k in ("pause", "break", "vacation", "seasonal", "busy", "unused")):
        return ChurnReason.TEMPORARY_BREAK
    if any(k in lower for k in ("lite", "downgrade", "downsell", "seats", "usage", "smaller")):
        return ChurnReason.LOW_USAGE
    if any(k in lower for k in ("setup", "trial", "onboard", "stuck", "integrat", "help")):
        return ChurnReason.SETUP_BLOCKER
    if any(k in lower for k in ("cancel", "competitor", "switch", "leaving", "stop")):
        return ChurnReason.HARD_CANCEL
    if user_turns < 2:
        return ChurnReason.AMBIGUOUS
    return (
        ChurnReason.TEMPORARY_BREAK
        if days_inactive > 14
        else ChurnReason.HARD_CANCEL
    )


def _build_preview_fallback(
    *,
    message: str,
    customer: PreviewCustomerContext,
    tenant: Tenant,
    policy: TenantOfferPolicy,
    user_turns: int,
) -> tuple[str, ChurnReason | None, dict[str, Any] | None]:
    reason = _infer_preview_churn_reason(
        message,
        days_inactive=customer.days_inactive,
        user_turns=user_turns,
    )
    if reason == ChurnReason.AMBIGUOUS and user_turns < 2:
        return (
            "I want to make sure we share the right option—is the main issue "
            "pricing, taking a temporary break, or getting set up?",
            reason,
            None,
        )

    raw_fallback: dict[str, Any] = {
        "ai_message": "Thank you for sharing that—here is the best option for your account.",
        "ready_to_classify": True,
        "churn_reason": reason.value,
        "classification": {
            "intent": ChurnIntent.PROCESS_CANCEL.value,
            "confidence": 0.9,
            "churn_reason_summary": message[:500],
            "suggested_action": {"type": "cancel"},
            "alternative_offer": None,
        },
    }
    routed = route_policy_offers(
        raw_fallback,
        days_inactive=customer.days_inactive,
        tenant=tenant,
        policy=policy,
        force_classify=True,
        exchange_count=user_turns,
    )
    routed_classification = (
        routed.get("classification")
        if isinstance(routed.get("classification"), dict)
        else None
    )
    return (
        str(routed.get("ai_message") or ""),
        ChurnReason(str(routed.get("churn_reason") or reason.value)),
        routed_classification,
    )


@router.get("/install-status", response_model=PortalInstallStatusResponse)
async def get_portal_install_status(
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
    db: AsyncSession = Depends(get_db),
) -> PortalInstallStatusResponse:
    """Return live embed verification count and most recent install diagnostic error."""
    _, tenant = founder_and_tenant

    stats_stmt = select(
        func.count(ChurnSession.id),
        func.max(ChurnSession.created_at),
    ).where(ChurnSession.tenant_id == tenant.id)
    row = (await db.execute(stats_stmt)).one()
    total_sessions = int(row[0] or 0)
    last_session_at = row[1]

    last_error: InstallDiagnosticError | None = None
    if (
        tenant.last_install_error_code
        and tenant.last_install_error_message
        and tenant.last_install_error_at is not None
    ):
        last_error = InstallDiagnosticError(
            code=tenant.last_install_error_code,
            message=tenant.last_install_error_message,
            origin=tenant.last_install_error_origin,
            occurred_at=tenant.last_install_error_at,
        )

    return PortalInstallStatusResponse(
        verified=total_sessions > 0,
        total_sessions=total_sessions,
        last_session_at=last_session_at,
        allowed_origins=list(tenant.allowed_origins or []),
        require_signed_customer_tokens=(
            True
            if tenant.require_signed_customer_tokens is None
            else bool(tenant.require_signed_customer_tokens)
        ),
        last_error=last_error,
    )


@router.post("/preview/start", response_model=PortalPreviewStartResponse)
async def start_portal_preview(
    body: PortalPreviewStartRequest = Body(
        default_factory=PortalPreviewStartRequest
    ),
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
) -> PortalPreviewStartResponse:
    """Generate a policy-grounded Turn-1 sandbox opening without DB or Stripe writes."""
    _, tenant = founder_and_tenant
    customer = _resolve_preview_customer(body)
    policy = TenantOfferPolicy.from_tenant(tenant)
    effective = policy.effective_allowed_intents(
        has_lite_price=bool(tenant.lite_price_id)
    )

    last_active_date = datetime.now(tz=timezone.utc).date() - timedelta(
        days=customer.days_inactive
    )
    _ = build_telemetry_context(
        stripe_customer_id="cus_preview00000000",
        subscription_tier=customer.tier,
        monthly_spend_usd=customer.monthly_spend_usd,
        last_active_date=last_active_date,
        subscription_status=customer.subscription_status,
        tenant=tenant,
    )

    opening_message = build_opening_message(
        subscription_tier=customer.tier,
        subscription_status=customer.subscription_status,
        days_inactive=customer.days_inactive,
        custom_context=None,
        allowed_intents=effective,
    )

    return PortalPreviewStartResponse(
        company_name=tenant.company_name,
        opening_message=opening_message,
        active_policy_summary=_summarize_active_policy(tenant, policy),
        simulated_customer=customer,
    )


@router.post("/preview/chat", response_model=PortalPreviewChatResponse)
async def chat_portal_preview(
    body: PortalPreviewChatRequest,
    founder_and_tenant: tuple[FounderUser, Tenant] = Depends(get_current_founder),
) -> PortalPreviewChatResponse:
    """Run one stateless sandbox turn through Gemini + deterministic TenantOfferPolicy routing."""
    _, tenant = founder_and_tenant
    customer = _resolve_preview_customer(body)
    policy = TenantOfferPolicy.from_tenant(tenant)
    last_active_date = datetime.now(tz=timezone.utc).date() - timedelta(
        days=customer.days_inactive
    )
    telemetry = build_telemetry_context(
        stripe_customer_id="cus_preview00000000",
        subscription_tier=customer.tier,
        monthly_spend_usd=customer.monthly_spend_usd,
        last_active_date=last_active_date,
        subscription_status=customer.subscription_status,
        tenant=tenant,
    )

    history = [
        {"role": turn.role, "content": turn.content} for turn in body.history
    ] + [{"role": "user", "content": body.message}]
    user_turns = sum(1 for item in history if item["role"] == "user")
    force_classify = user_turns >= 5

    detected_reason: str | None = None
    offer = None

    try:
        reply, ready, classification, raw = await call_gemini(
            telemetry=telemetry,
            conversation_history=history,
            force_classify=force_classify,
            tenant=tenant,
            exchange_count=user_turns,
            max_exchanges=5,
        )
        raw_reason = raw.get("churn_reason") if isinstance(raw, dict) else None
        detected_reason = str(raw_reason) if raw_reason is not None else None
        if ready:
            offer = classification
    except (GeminiFallbackError, Exception) as exc:
        logger.warning(
            "portal_preview_gemini_fallback",
            tenant_id=str(tenant.id),
            error_type=type(exc).__name__,
        )
        reply, fb_reason, fb_classification = _build_preview_fallback(
            message=body.message,
            customer=customer,
            tenant=tenant,
            policy=policy,
            user_turns=user_turns,
        )
        detected_reason = fb_reason.value if fb_reason is not None else None
        if fb_classification is not None:
            offer = _parse_classification(fb_classification)

    can_accept_simulated = (
        offer is not None and offer.intent != ChurnIntent.PROCESS_CANCEL
    )

    return PortalPreviewChatResponse(
        reply=reply,
        detected_reason=detected_reason,
        offer=offer,
        can_accept_simulated=can_accept_simulated,
        sandbox_notice=_PREVIEW_SANDBOX_NOTICE,
    )
