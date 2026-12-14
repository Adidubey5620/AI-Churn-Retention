"""Pydantic v2 request and response schemas for Clerk founder auth & onboarding."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class FounderSummary(BaseModel):
    """Public summary of a provisioned FounderUser."""

    model_config = ConfigDict(strict=True, frozen=True)

    id: UUID
    clerk_user_id: str
    email: str
    full_name: str | None = None
    role: str


class TenantAuthSummary(BaseModel):
    """Non-secret summary of a Tenant returned alongside auth state."""

    model_config = ConfigDict(strict=True, frozen=True)

    id: UUID
    company_name: str
    api_key_prefix: str | None = None
    signing_secret_prefix: str | None = None
    require_signed_customer_tokens: bool = True
    allowed_origins: list[str]
    stripe_connect_status: str
    billing_status: str


class AuthMeResponse(BaseModel):
    """Response for GET /api/auth/me."""

    model_config = ConfigDict(strict=True, frozen=True)

    provisioned: bool
    clerk_user_id: str
    founder: FounderSummary | None = None
    tenant: TenantAuthSummary | None = None


class WorkspaceCreateRequest(BaseModel):
    """Payload to atomically provision a founder workspace on POST /api/auth/workspace."""

    model_config = ConfigDict(strict=True, frozen=True)

    company_name: str = Field(..., min_length=2, max_length=255)
    email: str = Field(..., min_length=3, max_length=255)
    full_name: str | None = Field(default=None, max_length=255)
    allowed_origin: str | None = Field(default=None, max_length=500)

    @field_validator("company_name")
    @classmethod
    def _validate_company_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("company_name must be at least 2 characters")
        return cleaned

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not _EMAIL_PATTERN.match(cleaned):
            raise ValueError("email must be a valid email address")
        return cleaned

    @field_validator("full_name")
    @classmethod
    def _normalize_full_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("allowed_origin")
    @classmethod
    def _validate_allowed_origin(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().rstrip("/")
        if not cleaned:
            return None
        parsed = urlsplit(cleaned)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise ValueError("allowed_origin must be an http:// or https:// origin")
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError(
                "allowed_origin must be an origin without path, query, or fragment"
            )
        return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


class WorkspaceCreateResponse(BaseModel):
    """Response for POST /api/auth/workspace including one-time API key & signing secret."""

    model_config = ConfigDict(strict=True, frozen=True)

    provisioned: Literal[True] = True
    founder: FounderSummary
    tenant: TenantAuthSummary
    api_key: str
    signing_secret: str
