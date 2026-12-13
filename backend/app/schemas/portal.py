"""Pydantic v2 request and response schemas for Founder Portal settings & key rotation."""

from __future__ import annotations

from datetime import datetime
import math
import re
from typing import Annotated, Any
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

_STRIPE_PRICE_ID_PATTERN = re.compile(r"^price_[a-zA-Z0-9]+$")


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
