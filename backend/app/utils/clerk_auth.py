"""Clerk RS256 JWT verification and founder workspace dependencies (Phase 5)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.config import settings
from app.database import get_db
from app.models.founder import FounderUser
from app.models.tenant import Tenant

logger = structlog.get_logger(__name__)


class ClerkClaims(BaseModel):
    """Verified claims extracted from a Clerk RS256 session JWT."""

    model_config = ConfigDict(strict=True, frozen=True)

    clerk_user_id: str
    email: str | None = None
    full_name: str | None = None


@lru_cache(maxsize=4)
def _get_jwk_client(jwks_url: str) -> jwt.PyJWKClient:
    """Return a cached PyJWKClient for a given Clerk JWKS URL."""
    return jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)


def _normalize_pem_key(raw_key: str) -> str:
    return raw_key.strip().replace("\\n", "\n")


def _extract_optional_str(payload: dict[str, Any], key: str) -> str | None:
    raw = payload.get(key)
    if isinstance(raw, str):
        cleaned = raw.strip()
        return cleaned or None
    return None


def verify_clerk_token(token: str) -> ClerkClaims:
    """Verify a Clerk session JWT using RS256 and return normalized ClerkClaims."""
    pem_key = _normalize_pem_key(settings.CLERK_JWT_KEY)
    jwks_url = settings.CLERK_JWKS_URL.strip()

    signing_key: Any
    if pem_key:
        signing_key = pem_key
    elif jwks_url:
        try:
            signing_key = _get_jwk_client(jwks_url).get_signing_key_from_jwt(token).key
        except Exception as exc:
            logger.warning("clerk_jwks_key_lookup_failed", error=str(exc))
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication token",
            ) from exc
    else:
        logger.error("clerk_auth_not_configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk authentication is not configured.",
        )

    decode_kwargs: dict[str, Any] = {
        "algorithms": ["RS256"],
        "leeway": 10,
        "options": {
            "require": ["exp", "sub"],
            "verify_exp": True,
            "verify_nbf": True,
        },
    }
    issuer = settings.CLERK_ISSUER.strip()
    if issuer:
        decode_kwargs["issuer"] = issuer

    try:
        payload = jwt.decode(token, signing_key, **decode_kwargs)
    except jwt.InvalidTokenError as exc:
        logger.warning("clerk_jwt_verification_failed", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        ) from exc

    authorized_parties = settings.parsed_clerk_authorized_parties
    if authorized_parties:
        azp = payload.get("azp")
        if not isinstance(azp, str) or azp.strip() not in authorized_parties:
            logger.warning("clerk_azp_rejected", azp=azp)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token authorized party is not permitted",
            )

    sub = _extract_optional_str(payload, "sub")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token subject",
        )

    return ClerkClaims(
        clerk_user_id=sub,
        email=_extract_optional_str(payload, "email"),
        full_name=_extract_optional_str(payload, "name"),
    )


def get_current_clerk_claims(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> ClerkClaims:
    """Extract and verify Bearer Clerk JWT from the Authorization header."""
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization Bearer token",
        )

    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Authorization header format",
        )

    return verify_clerk_token(parts[1].strip())


async def get_current_founder(
    claims: ClerkClaims = Depends(get_current_clerk_claims),
    db: AsyncSession = Depends(get_db),
) -> tuple[FounderUser, Tenant]:
    """Resolve provisioned (FounderUser, Tenant) from verified Clerk claims."""
    founder_result = await db.execute(
        select(FounderUser).where(FounderUser.clerk_user_id == claims.clerk_user_id)
    )
    founder = founder_result.scalar_one_or_none()
    if founder is None:
        logger.warning(
            "founder_workspace_not_provisioned",
            clerk_user_id=claims.clerk_user_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace not provisioned",
        )

    tenant_result = await db.execute(
        select(Tenant).where(Tenant.id == founder.tenant_id)
    )
    tenant = tenant_result.scalar_one_or_none()
    if tenant is None:
        logger.warning(
            "founder_tenant_missing",
            founder_id=str(founder.id),
            tenant_id=str(founder.tenant_id),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace not provisioned",
        )

    return founder, tenant
