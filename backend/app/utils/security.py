from __future__ import annotations

import asyncio
import secrets

import bcrypt
import structlog
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.tenant import Tenant

logger = structlog.get_logger(__name__)


def hash_api_key(api_key: str) -> str:
    """Hash an API key using bcrypt for secure storage."""
    return bcrypt.hashpw(api_key.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_api_key(api_key: str, hashed: str) -> bool:
    """Verify a plaintext API key against its bcrypt hash."""
    try:
        return bcrypt.checkpw(api_key.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


async def verify_api_key_async(raw_key: str, key_hash: str) -> bool:
    """Verify a plaintext API key against its bcrypt hash without blocking the event loop."""
    return await asyncio.to_thread(verify_api_key, raw_key, key_hash)


def generate_tenant_api_key() -> tuple[str, str, str]:
    """Generate a one-time cr_live_* API key and return (plaintext, prefix, bcrypt_hash)."""
    plaintext_key = f"cr_live_{secrets.token_urlsafe(32)}"
    key_prefix = plaintext_key[:16]
    key_hash = hash_api_key(plaintext_key)
    return plaintext_key, key_prefix, key_hash


def _is_origin_allowed(origin: str, allowed_origins: list[str]) -> bool:
    """Return True if the request Origin is permitted by the tenant's allowlist."""
    normalized_origin = origin.strip().rstrip("/")
    normalized_allowed = {item.strip().rstrip("/") for item in allowed_origins if item}
    return "*" in normalized_allowed or normalized_origin in normalized_allowed


async def _find_matching_tenant(
    x_api_key: str,
    db: AsyncSession,
) -> Tenant | None:
    """Locate Tenant by indexed api_key_prefix first, falling back to prefixless legacy rows."""
    candidate_prefixes = list(
        dict.fromkeys(p for p in (x_api_key[:16], x_api_key[:12]) if p)
    )
    if candidate_prefixes:
        prefixed_result = await db.execute(
            select(Tenant).where(Tenant.api_key_prefix.in_(candidate_prefixes))
        )
        for tenant in prefixed_result.scalars().all():
            if await verify_api_key_async(x_api_key, tenant.api_key_hash):
                return tenant

    legacy_result = await db.execute(
        select(Tenant).where(Tenant.api_key_prefix.is_(None))
    )
    for tenant in legacy_result.scalars().all():
        if await verify_api_key_async(x_api_key, tenant.api_key_hash):
            return tenant

    return None


async def get_current_tenant(
    x_api_key: str = Header(..., alias="X-Api-Key"),
    origin: str | None = Header(default=None, alias="Origin"),
    db: AsyncSession = Depends(get_db),
) -> Tenant:
    """FastAPI dependency: authenticate X-Api-Key and enforce tenant allowed_origins."""
    tenant = await _find_matching_tenant(x_api_key, db)
    if tenant is not None:
        if origin is not None and not _is_origin_allowed(origin, tenant.allowed_origins or []):
            logger.warning(
                "tenant_origin_forbidden",
                tenant_id=str(tenant.id),
                origin=origin,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Origin '{origin}' is not allowed for this API key",
            )
        logger.info("tenant_authenticated", tenant_id=str(tenant.id))
        return tenant

    logger.warning("tenant_auth_failed", reason="no_matching_api_key")
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing API key",
    )
