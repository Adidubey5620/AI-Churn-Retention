from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.intent import ChurnIntent


class SessionStartRequest(BaseModel):
    """Request body to start a new churn-rescue session."""

    model_config = ConfigDict(strict=True, frozen=True)

    stripe_customer_id: str = Field(..., pattern=r"^cus_[a-zA-Z0-9]+$")
    subscription_tier: str = Field(..., min_length=1)
    subscription_status: str | None = Field(default=None, max_length=30)
    last_active_date: date
    monthly_spend_usd: float = Field(..., ge=0, le=100000)
    custom_context: dict[str, str] | None = Field(default=None, max_length=10)
    customer_signature: str | None = Field(default=None, max_length=256)
    signature_expires_at: int | None = Field(default=None, gt=0)

    @field_validator("last_active_date", mode="before")
    @classmethod
    def parse_iso_date(cls, value: object) -> object:
        """Accept ISO-8601 date strings (YYYY-MM-DD) from JSON under strict=True."""
        if isinstance(value, str):
            return date.fromisoformat(value)
        return value


class SessionStartResponse(BaseModel):
    """Response after successfully starting a churn-rescue session."""

    model_config = ConfigDict(strict=True, frozen=True)

    session_id: UUID
    ai_message: str
    session_status: Literal["ACTIVE"]
    exchange_count: int = 0
    max_exchanges: int = 5


class UserMessageRequest(BaseModel):
    """Request body for a user message in a churn-rescue session."""

    model_config = ConfigDict(strict=True, frozen=True)

    user_message: str = Field(..., min_length=1, max_length=2000)


class SuggestedAction(BaseModel):
    """An action the AI suggests to retain the customer."""

    model_config = ConfigDict(strict=True, frozen=True)

    type: Literal["pause", "discount", "downsell", "trial_extension", "cancel"]
    pause_duration_months: int | None = Field(default=None, ge=1, le=3)
    discount_percent: int | None = Field(default=None, ge=5, le=50)
    discount_duration_months: int | None = Field(default=None, ge=1, le=6)
    target_plan_name: str | None = Field(default=None, max_length=100)
    target_plan_price_usd: float | None = Field(default=None, ge=0)
    trial_extension_days: int | None = Field(default=None, ge=7, le=30)
    onboarding_url: str | None = Field(default=None, max_length=500)


class AlternativeOffer(BaseModel):
    """Bounded optional secondary retention offer."""

    model_config = ConfigDict(strict=True, frozen=True)

    intent: ChurnIntent
    suggested_action: SuggestedAction


class IntentClassification(BaseModel):
    """Result of Gemini intent classification for the session."""

    model_config = ConfigDict(strict=True, frozen=True)

    intent: ChurnIntent
    confidence: float = Field(..., ge=0, le=1)
    churn_reason_summary: str = Field(..., max_length=500)
    suggested_action: SuggestedAction
    alternative_offer: AlternativeOffer | None = None


class MessageResponse(BaseModel):
    """Response after processing a user message."""

    model_config = ConfigDict(strict=True, frozen=True)

    session_id: UUID
    ai_message: str
    intent_classified: bool
    classification: IntentClassification | None = None
    session_status: Literal["ACTIVE", "PENDING_USER_DECISION", "COMPLETED", "EXPIRED"]
    exchange_count: int


class ResolveRequest(BaseModel):
    """Request body to resolve a session (accept or decline the offer)."""

    model_config = ConfigDict(strict=True, frozen=True)

    user_decision: Literal["ACCEPT", "DECLINE"]
    selected_intent: ChurnIntent | None = None

    @field_validator("selected_intent", mode="before")
    @classmethod
    def parse_selected_intent(cls, value: object) -> object:
        """Accept ChurnIntent string values from JSON under strict=True."""
        if isinstance(value, str):
            return ChurnIntent(value)
        return value


class ResolveResponse(BaseModel):
    """Response after resolving a churn-rescue session."""

    model_config = ConfigDict(strict=True, frozen=True)

    session_id: UUID
    outcome: Literal[
        "PAUSED",
        "DISCOUNTED",
        "DOWNGRADED",
        "TRIAL_EXTENDED",
        "CANCELLED",
    ]
    stripe_action_taken: str
    stripe_subscription_id: str = Field(..., pattern=r"^sub_[a-zA-Z0-9]+$")
    confirmation_message: str
    onboarding_url: str | None = None
    session_status: Literal["COMPLETED", "STRIPE_ERROR"]


class ExpireResponse(BaseModel):
    """Response after marking an active session as expired."""

    model_config = ConfigDict(strict=True, frozen=True)

    session_id: UUID
    session_status: Literal["EXPIRED", "COMPLETED", "STRIPE_ERROR"]
