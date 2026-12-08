"""Session API routes — /api/session/* endpoints.

Phase 1: start + message (Gemini conversation).
Phase 2: resolve (Stripe execution) — implemented in Phase 2.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.session import ChurnSession, SessionMessage
from app.models.tenant import Tenant
from app.schemas.session import (
    MessageResponse,
    ResolveRequest,
    ResolveResponse,
    SessionStartRequest,
    SessionStartResponse,
    UserMessageRequest,
)
from app.services.gemini import GeminiFallbackError, call_gemini
from app.services.telemetry import build_telemetry_context, calculate_days_inactive
from app.utils.security import get_current_tenant

logger = structlog.get_logger(__name__)
limiter = Limiter(key_func=get_remote_address)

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


async def _get_active_session(
    session_id: UUID,
    tenant: Tenant,
    db: AsyncSession,
) -> ChurnSession:
    """Fetch a ChurnSession by ID, verify it belongs to the tenant, and is ACTIVE."""
    result = await db.execute(
        select(ChurnSession)
        .options(selectinload(ChurnSession.messages))
        .where(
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


# ---------------------------------------------------------------------------
# POST /api/session/start
# ---------------------------------------------------------------------------
@router.post("/start", response_model=SessionStartResponse, status_code=201)
@limiter.limit("10/minute")
async def start_session(
    request: Request,
    body: SessionStartRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> SessionStartResponse:
    """Start a new churn-rescue session and return Gemini's opening message."""
    log = logger.bind(
        tenant_id=str(tenant.id),
        stripe_customer_id=body.stripe_customer_id,
    )
    log.info("session_start_requested")

    # Build telemetry context
    telemetry = build_telemetry_context(
        stripe_customer_id=body.stripe_customer_id,
        subscription_tier=body.subscription_tier,
        monthly_spend_usd=body.monthly_spend_usd,
        last_active_date=body.last_active_date,
        custom_context=dict(body.custom_context) if body.custom_context else None,
    )
    days_inactive = telemetry["days_inactive"]

    # Call Gemini for the opening message (empty history = first message)
    ai_message = GEMINI_FALLBACK_MESSAGE
    try:
        ai_message, _, _, _ = await call_gemini(
            telemetry=telemetry,
            conversation_history=[],
        )
    except GeminiFallbackError as exc:
        log.error("gemini_fallback_on_session_start", error=str(exc))

    # Persist the ChurnSession
    session = ChurnSession(
        tenant_id=tenant.id,
        stripe_customer_id=body.stripe_customer_id,
        subscription_tier=body.subscription_tier,
        last_active_date=body.last_active_date,
        monthly_spend_usd=body.monthly_spend_usd,
        days_inactive=days_inactive,
        custom_context=dict(body.custom_context) if body.custom_context else {},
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
    )
    db.add(opening_msg)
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
@limiter.limit("10/minute")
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
        ai_message, intent_classified, classification, raw_response = await call_gemini(
            telemetry={
                "stripe_customer_id": session.stripe_customer_id,
                "subscription_tier": session.subscription_tier,
                "monthly_spend_usd": float(session.monthly_spend_usd),
                "last_active_date": session.last_active_date.isoformat(),
                "days_inactive": session.days_inactive,
                "is_inactive": session.days_inactive > 14,
                "custom_context": session.custom_context or {},
            },
            conversation_history=history,
            force_classify=force_classify,
        )
    except GeminiFallbackError as exc:
        log.error("gemini_fallback_on_message", error=str(exc))

    # Persist AI response
    ai_msg = SessionMessage(
        session_id=session.id,
        role="assistant",
        content=ai_message,
        gemini_raw=raw_response or None,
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


# ---------------------------------------------------------------------------
# POST /api/session/{session_id}/resolve — Phase 2 stub
# ---------------------------------------------------------------------------
@router.post("/{session_id}/resolve", response_model=ResolveResponse)
async def resolve_session(
    session_id: UUID,
    body: ResolveRequest,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> ResolveResponse:
    """Resolve a session — accept or decline the offer. Stripe execution in Phase 2."""
    logger.info(
        "session_resolve_requested",
        session_id=str(session_id),
        tenant_id=str(tenant.id),
        decision=body.user_decision,
    )
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Stripe execution will be implemented in Phase 2",
    )
