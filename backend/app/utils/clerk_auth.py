"""Clerk RS256 JWT verification and founder workspace dependencies (Phase 5)."""

from __future__ import annotations

from functools import lru_cache
import re
import textwrap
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


_PEM_ENVELOPE_PATTERN = re.compile(
    r"^(-----BEGIN [A-Z0-9 ]+-----)\s*(.*?)\s*(-----END [A-Z0-9 ]+-----)$",
    re.DOTALL,
)


def _normalize_pem_public_key(raw: str) -> str:
    """Normalize .env PEM public keys (quotes, escaped newlines, single-line spaces)."""
    cleaned = raw.strip()
    if len(cleaned) >= 2 and (
        (cleaned.startswith('"') and cleaned.endswith('"'))
        or (cleaned.startswith("'") and cleaned.endswith("'"))
    ):
        cleaned = cleaned[1:-1].strip()

    cleaned = (
        cleaned.replace("\\r\\n", "\n")
        .replace("\\n", "\n")
        .replace("\r\n", "\n")
        .strip()
    )
    if not cleaned:
        return ""

    match = _PEM_ENVELOPE_PATTERN.match(cleaned)
    if match:
        header, body, footer = match.group(1), match.group(2), match.group(3)
        compact_body = re.sub(r"\s+", "", body)
        if compact_body:
            wrapped_lines = textwrap.wrap(compact_body, 64)
            return "\n".join([header, *wrapped_lines, footer])
    return cleaned


def _extract_optional_str(payload: dict[str, Any], key: str) -> str | None:
    raw = payload.get(key)
    if isinstance(raw, str):
        cleaned = raw.strip()
        return cleaned or None
    return None


def verify_clerk_token(token: str) -> ClerkClaims:
    """Verify a Clerk session JWT using RS256 and return normalized ClerkClaims."""
    pem_key = _normalize_pem_public_key(settings.CLERK_JWT_KEY)
    jwks_url = settings.CLERK_JWKS_URL.strip()

    signing_key: Any
    if pem_key:
        signing_key = pem_key
    elif jwks_url:
        try:
            signing_key = _get_jwk_client(jwks_url).get_signing_key_from_jwt(token).key
        except jwt.PyJWKClientConnectionError as exc:
            logger.error("clerk_jwks_unreachable", error_type=type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to reach Clerk JWKS endpoint.",
            ) from exc
        except jwt.PyJWKClientError as exc:
            logger.warning("clerk_jwks_key_lookup_failed", error_type=type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token.",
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
    except jwt.InvalidKeyError as exc:
        logger.error("clerk_public_key_invalid", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk authentication public key is misconfigured.",
        ) from exc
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
    """Resolve provisioned (FounderUser, Tenant) in a single SQL JOIN."""
    result = await db.execute(
        select(FounderUser, Tenant)
        .join(Tenant, FounderUser.tenant_id == Tenant.id)
        .where(FounderUser.clerk_user_id == claims.clerk_user_id)
    )
    row = result.first()
    if row is None:
        logger.warning(
            "founder_workspace_not_provisioned",
            clerk_user_id=claims.clerk_user_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace not provisioned",
        )

    return row[0], row[1]
