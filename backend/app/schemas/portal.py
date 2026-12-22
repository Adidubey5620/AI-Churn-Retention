"""Pydantic v2 request and response schemas for Founder Portal settings & key rotation."""

from __future__ import annotations

from datetime import datetime
import math
import re
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.schemas.policy import TenantOfferPolicy
from app.schemas.session import IntentClassification

_STRIPE_PRICE_ID_PATTERN = re.compile(r"^price_[a-zA-Z0-9]+$")
_STRIPE_CHECKOUT_SESSION_PATTERN = re.compile(r"^cs_[a-zA-Z0-9_]+$")


def _coerce_price_float(value: Any) -> float | None:
    """Accept JSON int or float for USD price while rejecting bool/str under strict mode."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("lite_plan_price_usd must be a number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError("lite_plan_price_usd must be finite")
    return num


def _validate_single_origin(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("allowed_origins entries cannot be empty")
    if "*" in cleaned:
        raise ValueError("Wildcard '*' origins are not allowed")
    if any(ch.isspace() for ch in cleaned):
        raise ValueError("allowed_origins entries must not contain whitespace")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("allowed_origins entries must use http:// or https:// with a valid host")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("allowed_origins entries must not contain credentials")
    if not parsed.hostname:
        raise ValueError("allowed_origins entries must have a valid host")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("allowed_origins entry has an invalid port") from exc

    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError(
            "allowed_origins entries must be origins without path, query, or fragment"
        )
    return f"{scheme}://{parsed.netloc.lower()}"


class PortalTenantResponse(BaseModel):
    """Non-secret tenant configuration and status returned to the Founder Portal."""

    model_config = ConfigDict(strict=True, frozen=True)

    id: UUID
    company_name: str
    api_key_prefix: str | None = None
    signing_secret_prefix: str | None = None
    require_signed_customer_tokens: bool = True
    allowed_origins: list[str]
    lite_price_id: str | None = None
    lite_plan_name: str | None = None
    lite_plan_price_usd: float | None = None
    onboarding_url: str | None = None
    max_trial_extension_days: int
    offer_policy: TenantOfferPolicy
    stripe_account_id: str | None = None
    stripe_connect_status: str
    billing_status: str
    created_at: datetime
    updated_at: datetime


class PortalTenantUpdateRequest(BaseModel):
    """Partial update payload for PATCH /api/portal/tenant."""

    model_config = ConfigDict(strict=True, frozen=True)

    company_name: str | None = Field(default=None, max_length=255)
    allowed_origins: list[str] | None = Field(default=None, max_length=20)
    lite_price_id: str | None = Field(default=None, max_length=255)
    lite_plan_name: str | None = Field(default=None, max_length=100)
    lite_plan_price_usd: Annotated[
        float | None, BeforeValidator(_coerce_price_float)
    ] = Field(default=None, ge=0, le=100000)
    onboarding_url: str | None = Field(default=None, max_length=500)
    max_trial_extension_days: int | None = Field(default=None, ge=7, le=30)
    offer_policy: TenantOfferPolicy | None = None
    require_signed_customer_tokens: bool | None = None

    @field_validator("company_name")
    @classmethod
    def _validate_company_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not (2 <= len(cleaned) <= 255):
            raise ValueError("company_name must be between 2 and 255 characters")
        return cleaned

    @field_validator("allowed_origins")
    @classmethod
    def _validate_allowed_origins(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        seen: set[str] = set()
        normalized: list[str] = []
        for entry in value:
            origin = _validate_single_origin(entry)
            if origin not in seen:
                seen.add(origin)
                normalized.append(origin)
        return normalized

    @field_validator("lite_price_id")
    @classmethod
    def _validate_lite_price_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _STRIPE_PRICE_ID_PATTERN.match(cleaned):
            raise ValueError("lite_price_id must match ^price_[a-zA-Z0-9]+$")
        return cleaned

    @field_validator("lite_plan_name")
    @classmethod
    def _validate_lite_plan_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("onboarding_url")
    @classmethod
    def _validate_onboarding_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if any(ch.isspace() for ch in cleaned):
            raise ValueError("onboarding_url must not contain whitespace")
        parsed = urlsplit(cleaned)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc or not parsed.hostname:
            raise ValueError("onboarding_url must be an http:// or https:// URL with a valid host")
        try:
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("onboarding_url has an invalid port") from exc
        return cleaned

    @model_validator(mode="after")
    def _reject_explicit_nulls_for_required_fields(self) -> PortalTenantUpdateRequest:
        non_nullable = (
            "company_name",
            "allowed_origins",
            "max_trial_extension_days",
            "offer_policy",
            "require_signed_customer_tokens",
        )
        for field_name in non_nullable:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class ApiKeyRotateResponse(BaseModel):
    """One-time API key reveal returned by POST /api/portal/api-key/rotate."""

    model_config = ConfigDict(strict=True, frozen=True)

    api_key: str
    api_key_prefix: str
    rotated_at: datetime


class SigningSecretRotateResponse(BaseModel):
    """One-time HMAC signing secret reveal returned by POST /api/portal/signing-secret/rotate."""

    model_config = ConfigDict(strict=True, frozen=True)

    signing_secret: str
    signing_secret_prefix: str
    rotated_at: datetime


class BillingCheckoutResponse(BaseModel):
    """Response returned by POST /api/portal/billing/checkout."""

    model_config = ConfigDict(strict=True, frozen=True)

    checkout_url: str
    session_id: str


class BillingPortalResponse(BaseModel):
    """Response returned by POST /api/portal/billing/portal."""

    model_config = ConfigDict(strict=True, frozen=True)

    portal_url: str


class BillingSyncRequest(BaseModel):
    """Optional payload for POST /api/portal/billing/sync."""

    model_config = ConfigDict(strict=True, frozen=True)

    session_id: str | None = Field(default=None, max_length=255)

    @field_validator("session_id")
    @classmethod
    def _validate_session_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _STRIPE_CHECKOUT_SESSION_PATTERN.match(cleaned):
            raise ValueError(
                "session_id must be a valid Stripe Checkout Session ID (cs_...)"
            )
        return cleaned


class BillingSyncResponse(BaseModel):
    """Updated platform billing status returned by POST /api/portal/billing/sync."""

    model_config = ConfigDict(strict=True, frozen=True)

    synced: bool
    billing_status: str
    billing_customer_id: str | None = None
    billing_subscription_id: str | None = None
    detail: str


class OnboardingChecklist(BaseModel):
    """Founder onboarding milestones surfaced on GET /api/portal/overview."""

    model_config = ConfigDict(strict=True, frozen=True)

    workspace_created: bool = True
    stripe_connected: bool
    billing_active: bool
    origin_configured: bool
    first_session_seen: bool


class RecentSessionItem(BaseModel):
    """Compact ChurnSession row returned in GET /api/portal/overview."""

    model_config = ConfigDict(strict=True, frozen=True)

    id: UUID
    stripe_customer_id: str
    subscription_tier: str
    intent: str | None = None
    outcome: str | None = None
    status: str
    created_at: datetime


class PortalOverviewResponse(BaseModel):
    """Tenant-scoped KPIs, onboarding progress, and recent sessions."""

    model_config = ConfigDict(strict=True, frozen=True)

    total_sessions: int
    completed_sessions: int
    saved_sessions: int
    cancelled_sessions: int
    save_rate_percent: float
    active_attributions: int
    total_retained_revenue_cents: int
    total_commission_due_cents: int
    onboarding: OnboardingChecklist
    recent_sessions: list[RecentSessionItem]


class AttributionItem(BaseModel):
    """SavedAttribution row returned by GET /api/portal/ledger."""

    model_config = ConfigDict(strict=True, frozen=True)

    id: UUID
    churn_session_id: UUID
    stripe_customer_id: str
    stripe_subscription_id: str
    saved_outcome: str
    commission_rate_bps: int
    cycles_total: int
    cycles_billed: int
    status: str
    created_at: datetime


class CommissionLedgerItem(BaseModel):
    """CommissionLedger entry returned by GET /api/portal/ledger."""

    model_config = ConfigDict(strict=True, frozen=True)

    id: UUID
    attribution_id: UUID
    stripe_subscription_id: str
    stripe_invoice_id: str
    currency: str
    invoice_paid_cents: int
    commission_rate_bps: int
    commission_due_cents: int
    cycle_number: int
    created_at: datetime


class LedgerSummary(BaseModel):
    """Aggregate attribution counts and commission totals for GET /api/portal/ledger."""

    model_config = ConfigDict(strict=True, frozen=True)

    total_invoice_paid_cents: int
    total_commission_due_cents: int
    active_attributions_count: int
    completed_attributions_count: int
    churned_attributions_count: int


class PortalLedgerResponse(BaseModel):
    """Tenant-scoped commission ledger summary, attributions, and invoice entries."""

    model_config = ConfigDict(strict=True, frozen=True)

    summary: LedgerSummary
    attributions: list[AttributionItem]
    entries: list[CommissionLedgerItem]


def _coerce_non_bool_float(value: Any) -> float | None:
    """Accept JSON int or float for spend while rejecting bool/str under strict mode."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("monthly_spend_usd must be a number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError("monthly_spend_usd must be finite")
    return num


class InstallDiagnosticError(BaseModel):
    """Most recent install diagnostic failure recorded for a tenant."""

    model_config = ConfigDict(strict=True, frozen=True)

    code: str
    message: str
    origin: str | None = None
    occurred_at: datetime


class PortalInstallStatusResponse(BaseModel):
    """Live installation verification and diagnostic status returned to /dashboard/install."""

    model_config = ConfigDict(strict=True, frozen=True)

    verified: bool
    total_sessions: int
    last_session_at: datetime | None = None
    allowed_origins: list[str]
    require_signed_customer_tokens: bool
    last_error: InstallDiagnosticError | None = None


class PreviewCustomerContext(BaseModel):
    """Simulated subscriber telemetry echoed by sandbox preview endpoints."""

    model_config = ConfigDict(strict=True, frozen=True)

    tier: str = Field(default="Pro Plan", min_length=1, max_length=100)
    monthly_spend_usd: float = Field(default=99.0, ge=0, le=100000)
    days_inactive: int = Field(default=2, ge=0, le=3650)
    subscription_status: Literal["active", "trialing"] = "active"


class PortalPreviewStartRequest(BaseModel):
    """Optional simulated customer overrides for POST /api/portal/preview/start."""

    model_config = ConfigDict(strict=True, frozen=True)

    tier: str | None = Field(default=None, max_length=100)
    monthly_spend_usd: Annotated[
        float | None, BeforeValidator(_coerce_non_bool_float)
    ] = Field(default=None, ge=0, le=100000)
    days_inactive: int | None = Field(default=None, ge=0, le=3650)
    subscription_status: Literal["active", "trialing"] | None = None

    @field_validator("tier")
    @classmethod
    def _clean_tier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class PortalPreviewStartResponse(BaseModel):
    """Deterministic opening message and effective policy summary for sandbox preview."""

    model_config = ConfigDict(strict=True, frozen=True)

    company_name: str
    opening_message: str
    active_policy_summary: list[str]
    simulated_customer: PreviewCustomerContext


class PreviewHistoryTurn(BaseModel):
    """Single message turn inside POST /api/portal/preview/chat."""

    model_config = ConfigDict(strict=True, frozen=True)

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=2000)

    @field_validator("content")
    @classmethod
    def _require_non_blank_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("history content cannot be blank")
        return cleaned


class PortalPreviewChatRequest(BaseModel):
    """Stateless sandbox preview turn request (capped at 20 history turns)."""

    model_config = ConfigDict(strict=True, frozen=True)

    message: str = Field(..., min_length=1, max_length=2000)
    history: list[PreviewHistoryTurn] = Field(default_factory=list, max_length=20)
    tier: str | None = Field(default=None, max_length=100)
    monthly_spend_usd: Annotated[
        float | None, BeforeValidator(_coerce_non_bool_float)
    ] = Field(default=None, ge=0, le=100000)
    days_inactive: int | None = Field(default=None, ge=0, le=3650)
    subscription_status: Literal["active", "trialing"] | None = None

    @field_validator("message")
    @classmethod
    def _require_non_blank_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("message cannot be blank")
        return cleaned

    @field_validator("tier")
    @classmethod
    def _clean_tier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class PortalPreviewChatResponse(BaseModel):
    """Policy-grounded sandbox AI reply (zero Stripe calls, zero DB writes)."""

    model_config = ConfigDict(strict=True, frozen=True)

    reply: str
    detected_reason: str | None = None
    offer: IntentClassification | None = None
    can_accept_simulated: bool
    sandbox_notice: str
