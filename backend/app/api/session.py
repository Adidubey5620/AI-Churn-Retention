"""Session API routes — /api/session/* endpoints.

Phase 1: start + message (Gemini conversation).
Phase 2: resolve (Stripe execution) — implemented in Phase 2.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from cryptography.fernet import InvalidToken
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.database import get_db
from app.models.session import ChurnSession, SessionMessage
from app.models.tenant import Tenant
from app.schemas.intent import ChurnIntent
from app.schemas.policy import TenantOfferPolicy
from app.schemas.session import (
    ExpireResponse,
    MessageResponse,
    ResolveRequest,
    ResolveResponse,
    SessionStartRequest,
    SessionStartResponse,
    UserMessageRequest,
)
from app.services.commission import create_saved_attribution
from app.services.gemini import GeminiFallbackError, call_gemini
from app.services.stripe_engine import (
    AlreadyOnLitePlanError,
    NoActiveSubscriptionError,
    StripeExecutionError,
    resolve_stripe_action,
)
from app.services.telemetry import build_opening_message, build_telemetry_context
from app.utils.rate_limit import limiter
from app.utils.security import (
    clear_install_error,
    decrypt_signing_secret,
    diagnose_customer_token_signature,
    get_current_tenant,
    record_install_error,
)

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/session", tags=["session"])

SESSION_EXPIRY_MINUTES = 15
MAX_EXCHANGES = 5

# ---------------------------------------------------------------------------
# Fallback message shown if Gemini is unavailable
# ---------------------------------------------------------------------------
GEMINI_FALLBACK_MESSAGE = (
    "Thank you for reaching out. We're experiencing a brief technical hiccup. "
    "Could you tell us in your own words what's prompting you to cancel today? "
    "We'll do our best to help."
)


def _get_session_expiry() -> datetime:
    return datetime.now(tz=timezone.utc) + timedelta(minutes=SESSION_EXPIRY_MINUTES)


def resolve_tenant_stripe_account(tenant: Tenant) -> str | None:
    """Return connected stripe_account_id or fail closed outside development/sandbox."""
    if tenant.stripe_connect_status == "CONNECTED" and tenant.stripe_account_id:
        return tenant.stripe_account_id

    allow_unconnected_sandbox = (
        settings.ENVIRONMENT.strip().lower() == "development"
        or (
            settings.ALLOW_STRIPE_SANDBOX_IN_PRODUCTION
            and settings.STRIPE_SECRET_KEY.strip().startswith("sk_test_")
        )
    )
    if (
        allow_unconnected_sandbox
        and tenant.stripe_account_id is None
        and tenant.stripe_connect_status != "DISCONNECTED"
    ):
        return None

    logger.warning(
        "stripe_connect_required_blocked",
        tenant_id=str(tenant.id),
        environment=settings.ENVIRONMENT,
        stripe_connect_status=tenant.stripe_connect_status,
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Stripe Connect account is not connected for this workspace.",
    )


async def _get_active_session(
    session_id: UUID,
    tenant: Tenant,
    db: AsyncSession,
    *,
    for_update: bool = False,
) -> ChurnSession:
    """Fetch a ChurnSession by ID, verify it belongs to the tenant, and is ACTIVE."""
    stmt = (
        select(ChurnSession)
        .options(selectinload(ChurnSession.messages))
        .where(
            ChurnSession.id == session_id,
            ChurnSession.tenant_id == tenant.id,
        )
    )
    if for_update:
        stmt = stmt.with_for_update()

    result = await db.execute(stmt)
    session = result.scalar_one_or_none()

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    # Check expiry
    if session.expires_at and datetime.now(tz=timezone.utc) > session.expires_at.replace(tzinfo=timezone.utc):
        session.status = "EXPIRED"
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Session has expired. Please start a new session.",
        )

    if session.status not in ("ACTIVE", "PENDING_USER_DECISION"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Session is not active (status: {session.status})",
        )

    return session


async def _enforce_customer_token_signature(
    tenant: Tenant,
    stripe_customer_id: str,
    customer_signature: str | None,
    signature_expires_at: int | None,
    *,
    db: AsyncSession,
    origin: str | None = None,
) -> None:
    """Enforce per-customer HMAC-SHA256 embed token verification when enabled on tenant."""
    if tenant.require_signed_customer_tokens is False:
        return

    if not tenant.signing_secret_encrypted:
        if settings.ENVIRONMENT.strip().lower() == "development":
            logger.warning(
                "signing_secret_missing_dev_bypass",
                tenant_id=str(tenant.id),
            )
            return
        logger.warning(
            "signing_secret_missing_blocked",
            tenant_id=str(tenant.id),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Customer token signing secret is not configured for this workspace.",
        )

    if (
        customer_signature is None
        or not customer_signature.strip()
        or signature_expires_at is None
    ):
        detail_msg = "Signed customer token is required to start a retention session."
        await record_install_error(
            db=db,
            tenant=tenant,
            code="MISSING_CUSTOMER_SIGNATURE",
            message=detail_msg,
            origin=origin,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail_msg,
        )

    try:
        plaintext_secret = decrypt_signing_secret(tenant.signing_secret_encrypted)
    except (InvalidToken, ValueError) as exc:
        logger.error(
            "signing_secret_decryption_failed",
            tenant_id=str(tenant.id),
            error=type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to verify customer token signing secret.",
        ) from exc

    failure_code = diagnose_customer_token_signature(
        signing_secret=plaintext_secret,
        stripe_customer_id=stripe_customer_id,
        expires_at=signature_expires_at,
        provided_signature=customer_signature,
        max_ttl_seconds=settings.CUSTOMER_SIGNATURE_MAX_TTL_SECONDS,
    )
    if failure_code is not None:
        diag_message = (
            "Customer token signature has expired."
            if failure_code == "SIGNATURE_EXPIRED"
            else "Invalid customer token signature."
        )
        await record_install_error(
            db=db,
            tenant=tenant,
            code=failure_code,
            message=diag_message,
            origin=origin,
        )
        logger.warning(
            "customer_token_signature_rejected",
            tenant_id=str(tenant.id),
            stripe_customer_id=stripe_customer_id,
            reason=failure_code,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired customer token signature.",
        )


# ---------------------------------------------------------------------------
# POST /api/session/start
# ---------------------------------------------------------------------------
@router.post("/start", response_model=SessionStartResponse, status_code=201)
@limiter.limit(lambda: settings.SESSION_RATE_LIMIT)
async def start_session(
    request: Request,
    body: SessionStartRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> SessionStartResponse:
    """Start a new churn-rescue session and return the deterministic Turn-1 greeting."""
    log = logger.bind(
        tenant_id=str(tenant.id),
        stripe_customer_id=body.stripe_customer_id,
    )
    log.info("session_start_requested")

    await _enforce_customer_token_signature(
        tenant,
        body.stripe_customer_id,
        body.customer_signature,
        body.signature_expires_at,
        db=db,
        origin=request.headers.get("origin"),
    )

    # Build telemetry context
    custom_ctx = dict(body.custom_context) if body.custom_context else None
    telemetry = build_telemetry_context(
        stripe_customer_id=body.stripe_customer_id,
        subscription_tier=body.subscription_tier,
        monthly_spend_usd=body.monthly_spend_usd,
        last_active_date=body.last_active_date,
        custom_context=custom_ctx,
        subscription_status=body.subscription_status,
        tenant=tenant,
    )
    days_inactive = telemetry["days_inactive"]

    # Deterministic Turn-1 greeting (zero Gemini latency; LLM starts on Turn 2 /message)
    policy = TenantOfferPolicy.from_tenant(tenant)
    allowed_intents = policy.effective_allowed_intents(
        has_lite_price=bool(tenant.lite_price_id)
    )
    ai_message = build_opening_message(
        subscription_tier=body.subscription_tier,
        subscription_status=body.subscription_status,
        days_inactive=days_inactive,
        custom_context=custom_ctx,
        allowed_intents=allowed_intents,
    )

    # Persist the ChurnSession
    session = ChurnSession(
        tenant_id=tenant.id,
        stripe_customer_id=body.stripe_customer_id,
        subscription_tier=body.subscription_tier,
        subscription_status=body.subscription_status,
        last_active_date=body.last_active_date,
        monthly_spend_usd=body.monthly_spend_usd,
        days_inactive=days_inactive,
        custom_context=custom_ctx or {},
        status="ACTIVE",
        exchange_count=0,
        expires_at=_get_session_expiry(),
    )
    db.add(session)
    await db.flush()  # Get session.id before inserting message

    # Persist opening AI message
    opening_msg = SessionMessage(
        session_id=session.id,
        role="assistant",
        content=ai_message,
        gemini_raw=None,
    )
    db.add(opening_msg)
    clear_install_error(tenant)
    await db.commit()
    await db.refresh(session)

    log.info("session_created", session_id=str(session.id), days_inactive=days_inactive)

    return SessionStartResponse(
        session_id=session.id,
        ai_message=ai_message,
        session_status="ACTIVE",
        exchange_count=0,
        max_exchanges=MAX_EXCHANGES,
    )


# ---------------------------------------------------------------------------
# POST /api/session/{session_id}/message
# ---------------------------------------------------------------------------
@router.post("/{session_id}/message", response_model=MessageResponse)
@limiter.limit(lambda: settings.SESSION_RATE_LIMIT)
async def send_message(
    request: Request,
    session_id: UUID,
    body: UserMessageRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Process a user message, call Gemini, and return the AI response."""
    log = logger.bind(session_id=str(session_id), tenant_id=str(tenant.id))
    log.info("user_message_received")

    session = await _get_active_session(session_id, tenant, db)

    # Sanitize and enforce input length cap (2000 chars)
    user_text = body.user_message[:2000]

    # Build conversation history from DB messages
    history: list[dict[str, str]] = [
        {"role": msg.role if msg.role == "user" else "assistant", "content": msg.content}
        for msg in sorted(session.messages, key=lambda m: m.created_at)
    ]

    # Persist the user message first
    user_msg = SessionMessage(
        session_id=session.id,
        role="user",
        content=user_text,
    )
    db.add(user_msg)

    # Check if we're at the exchange cap → force classification
    force_classify = session.exchange_count >= (MAX_EXCHANGES - 1)

    # Add user message to history for this Gemini call
    history.append({"role": "user", "content": user_text})

    # Call Gemini
    ai_message = GEMINI_FALLBACK_MESSAGE
    intent_classified = False
    classification = None
    raw_response: dict = {}

    try:
        telemetry = build_telemetry_context(
            stripe_customer_id=session.stripe_customer_id,
            subscription_tier=session.subscription_tier,
            monthly_spend_usd=float(session.monthly_spend_usd),
            last_active_date=session.last_active_date,
            custom_context=session.custom_context or {},
            subscription_status=getattr(session, "subscription_status", None),
            tenant=tenant,
        )
        ai_message, intent_classified, classification, raw_response = await call_gemini(
            telemetry=telemetry,
            conversation_history=history,
            force_classify=force_classify,
            tenant=tenant,
            exchange_count=session.exchange_count or 0,
            max_exchanges=MAX_EXCHANGES,
        )
    except GeminiFallbackError as exc:
        log.error("gemini_fallback_on_message", error=str(exc))

    # Persist post-override sanitized AI response (authoritative source for /resolve)
    persisted_raw: dict | None = dict(raw_response) if raw_response else None
    if intent_classified and classification:
        persisted_raw = persisted_raw or {}
        persisted_raw["classification"] = classification.model_dump(mode="json")

    ai_msg = SessionMessage(
        session_id=session.id,
        role="assistant",
        content=ai_message,
        gemini_raw=persisted_raw,
    )
    db.add(ai_msg)

    # Update session
    session.exchange_count = (session.exchange_count or 0) + 1
    new_status = "ACTIVE"

    if intent_classified and classification:
        session.intent = classification.intent.value
        session.confidence = classification.confidence
        session.churn_reason_summary = classification.churn_reason_summary
        new_status = "PENDING_USER_DECISION"
        session.status = new_status
    else:
        session.status = new_status

    await db.commit()

    log.info(
        "message_processed",
        exchange_count=session.exchange_count,
        intent_classified=intent_classified,
        intent=classification.intent if classification else None,
    )

    return MessageResponse(
        session_id=session.id,
        ai_message=ai_message,
        intent_classified=intent_classified,
        classification=classification,
        session_status=new_status,  # type: ignore[arg-type]
        exchange_count=session.exchange_count,
    )


def _extract_offered_actions(
    session: ChurnSession,
    primary_intent: ChurnIntent,
) -> dict[ChurnIntent, dict[str, object]]:
    """Build {intent: suggested_action_dict} from the latest sanitized classification message."""
    for msg in sorted(session.messages, key=lambda m: m.created_at, reverse=True):
        if msg.role == "assistant" and isinstance(msg.gemini_raw, dict):
            classification = msg.gemini_raw.get("classification")
            if isinstance(classification, dict):
                offered: dict[ChurnIntent, dict[str, object]] = {}
                try:
                    msg_primary = ChurnIntent(
                        str(classification.get("intent") or primary_intent.value)
                    )
                except ValueError:
                    msg_primary = primary_intent
                primary_action = classification.get("suggested_action")
                offered[msg_primary] = (
                    dict(primary_action) if isinstance(primary_action, dict) else {}
                )

                alt = classification.get("alternative_offer")
                if isinstance(alt, dict) and alt.get("intent") is not None:
                    try:
                        alt_intent = ChurnIntent(str(alt["intent"]))
                        alt_action = alt.get("suggested_action")
                        offered[alt_intent] = (
                            dict(alt_action) if isinstance(alt_action, dict) else {}
                        )
                    except ValueError:
                        pass

                return offered

    # Backward compatibility for minimal fixtures without a stored gemini_raw row
    return {primary_intent: {}}


def _action_params_from_dict(action: dict[str, object]) -> tuple[int, int, int, int]:
    """Extract (pause_months, discount_percent, discount_months, trial_days) with defaults."""
    pause_months = (
        int(action["pause_duration_months"])  # type: ignore[arg-type]
        if action.get("pause_duration_months") is not None
        else 3
    )
    discount_percent = (
        int(action["discount_percent"])  # type: ignore[arg-type]
        if action.get("discount_percent") is not None
        else 20
    )
    discount_months = (
        int(action["discount_duration_months"])  # type: ignore[arg-type]
        if action.get("discount_duration_months") is not None
        else 3
    )
    trial_days = (
        int(action["trial_extension_days"])  # type: ignore[arg-type]
        if action.get("trial_extension_days") is not None
        else 14
    )
    return pause_months, discount_percent, discount_months, trial_days


# ---------------------------------------------------------------------------
# POST /api/session/{session_id}/resolve — Phase 2 + Phase 4A/4A.1 Stripe Execution
# ---------------------------------------------------------------------------
@router.post("/{session_id}/resolve", response_model=ResolveResponse)
@limiter.limit(lambda: settings.SESSION_RATE_LIMIT)
async def resolve_session(
    request: Request,
    session_id: UUID,
    body: ResolveRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> ResolveResponse:
    """Resolve a classified churn session by executing the Stripe billing action."""
    log = logger.bind(
        session_id=str(session_id),
        tenant_id=str(tenant.id),
        decision=body.user_decision,
        selected_intent=body.selected_intent.value if body.selected_intent else None,
    )
    log.info("session_resolve_requested")

    session = await _get_active_session(session_id, tenant, db, for_update=True)

    if not session.intent:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Session has not been classified yet.",
        )

    try:
        primary_intent = ChurnIntent(session.intent)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid classified intent on session: {session.intent}",
        ) from exc

    offered_actions = _extract_offered_actions(session, primary_intent)

    if body.user_decision == "ACCEPT":
        chosen_intent = body.selected_intent or primary_intent
        if body.selected_intent is not None and body.selected_intent not in offered_actions:
            log.warning(
                "resolve_selected_intent_rejected",
                selected_intent=body.selected_intent.value,
                allowed_intents=[i.value for i in offered_actions],
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected offer was not offered in this session.",
            )
        policy = TenantOfferPolicy.from_tenant(tenant)
        policy_allowed = policy.effective_allowed_intents(
            has_lite_price=bool(tenant.lite_price_id)
        )
        if chosen_intent != ChurnIntent.PROCESS_CANCEL and chosen_intent not in policy_allowed:
            log.warning(
                "resolve_offer_disallowed_by_tenant_policy",
                chosen_intent=chosen_intent.value,
                policy_allowed=[i.value for i in policy_allowed],
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected offer is not enabled for this tenant.",
            )
        chosen_action = offered_actions.get(chosen_intent, {})
    else:
        chosen_intent = primary_intent
        chosen_action = offered_actions.get(primary_intent, {})

    pause_months, discount_percent, discount_months, trial_days = (
        _action_params_from_dict(chosen_action)
    )
    stripe_account = resolve_tenant_stripe_account(tenant)

    try:
        result = await resolve_stripe_action(
            session_id=str(session.id),
            stripe_customer_id=session.stripe_customer_id,
            existing_subscription_id=session.stripe_subscription_id,
            intent=chosen_intent,
            user_decision=body.user_decision,
            pause_duration_months=pause_months,
            discount_percent=discount_percent,
            discount_duration_months=discount_months,
            lite_price_id=tenant.lite_price_id,
            lite_plan_name=tenant.lite_plan_name,
            trial_extension_days=trial_days,
            max_trial_extension_days=tenant.max_trial_extension_days,
            onboarding_url=tenant.onboarding_url,
            stripe_account=stripe_account,
        )
    except NoActiveSubscriptionError as exc:
        log.warning(
            "no_active_stripe_subscription",
            stripe_customer_id=session.stripe_customer_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active Stripe subscription found for this customer.",
        ) from exc
    except AlreadyOnLitePlanError as exc:
        log.warning(
            "already_on_lite_plan",
            stripe_subscription_id=exc.stripe_subscription_id,
            lite_price_id=exc.lite_price_id,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Subscription is already on the Lite plan.",
        ) from exc
    except StripeExecutionError as exc:
        session.user_decision = body.user_decision
        session.outcome = "STRIPE_ERROR"
        session.status = "STRIPE_ERROR"
        session.stripe_error_log = exc.error_log
        await db.commit()
        log.error("session_resolve_stripe_failed", error_log=exc.error_log)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "We hit a snag processing your billing request. "
                "Our team has been notified and will follow up within 24 hours."
            ),
        ) from exc

    if body.user_decision == "ACCEPT":
        session.intent = chosen_intent.value
    session.stripe_subscription_id = result.stripe_subscription_id
    session.user_decision = body.user_decision
    session.outcome = result.db_outcome
    session.stripe_action_taken = result.stripe_action_taken
    session.stripe_error_log = result.stripe_error_log
    session.status = result.session_status

    await create_saved_attribution(
        db,
        tenant_id=tenant.id,
        churn_session_id=session.id,
        stripe_customer_id=session.stripe_customer_id,
        stripe_subscription_id=result.stripe_subscription_id,
        saved_outcome=result.db_outcome,
        session_status=result.session_status,
    )
    await db.commit()

    log.info(
        "session_resolved",
        intent=session.intent,
        outcome=result.outcome,
        stripe_action_taken=result.stripe_action_taken,
        stripe_subscription_id=result.stripe_subscription_id,
        session_status=result.session_status,
    )

    return ResolveResponse(
        session_id=session.id,
        outcome=result.outcome,
        stripe_action_taken=result.stripe_action_taken,
        stripe_subscription_id=result.stripe_subscription_id,
        confirmation_message=result.confirmation_message,
        onboarding_url=result.onboarding_url,
        session_status=result.session_status,
    )


# ---------------------------------------------------------------------------
# POST /api/session/{session_id}/expire — Phase 3 Modal Dismissal Cleanup
# ---------------------------------------------------------------------------
@router.post("/{session_id}/expire", response_model=ExpireResponse)
@limiter.limit(lambda: settings.SESSION_RATE_LIMIT)
async def expire_session(
    request: Request,
    session_id: UUID,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> ExpireResponse:
    """Mark an active or pending session as EXPIRED when dismissed by the user."""
    result = await db.execute(
        select(ChurnSession).where(
            ChurnSession.id == session_id,
            ChurnSession.tenant_id == tenant.id,
        )
    )
    session = result.scalar_one_or_none()

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    if session.status in ("ACTIVE", "PENDING_USER_DECISION", "EXPIRED"):
        if session.status != "EXPIRED":
            session.status = "EXPIRED"
            await db.commit()
            logger.info(
                "session_expired_by_client",
                session_id=str(session.id),
                tenant_id=str(tenant.id),
            )
        return ExpireResponse(session_id=session.id, session_status="EXPIRED")

    return ExpireResponse(
        session_id=session.id,
        session_status=session.status,  # type: ignore[arg-type]
    )
