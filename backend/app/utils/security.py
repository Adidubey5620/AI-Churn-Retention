from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import secrets
import time

import bcrypt
from cryptography.fernet import Fernet
import structlog
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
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


def _get_signing_secret_fernet() -> Fernet:
    """Return Fernet cipher using SIGNING_SECRET_ENCRYPTION_KEY or SESSION_SECRET fallback."""
    raw_key = settings.SIGNING_SECRET_ENCRYPTION_KEY.strip()
    if raw_key:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise ValueError("Invalid SIGNING_SECRET_ENCRYPTION_KEY Fernet key") from exc
    digest = hashlib.sha256(
        f"churn-rescue-signing-secret:{settings.SESSION_SECRET}".encode("utf-8")
    ).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_signing_secret(plaintext: str) -> str:
    """Encrypt a tenant signing secret at rest via Fernet."""
    return _get_signing_secret_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_signing_secret(ciphertext: str) -> str:
    """Decrypt a tenant signing secret stored in Neon."""
    return _get_signing_secret_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def generate_tenant_signing_secret() -> tuple[str, str, str]:
    """Generate a one-time cr_sig_* signing secret and return (plaintext, prefix, encrypted)."""
    plaintext_secret = f"cr_sig_{secrets.token_urlsafe(32)}"
    secret_prefix = plaintext_secret[:16]
    encrypted_secret = encrypt_signing_secret(plaintext_secret)
    return plaintext_secret, secret_prefix, encrypted_secret


def compute_customer_token_signature(
    signing_secret: str,
    stripe_customer_id: str,
    expires_at: int,
) -> str:
    """Compute lowercase HMAC-SHA256 hex digest for '{stripe_customer_id}:{expires_at}'."""
    message = f"{stripe_customer_id}:{expires_at}".encode("utf-8")
    return hmac.new(signing_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_customer_token_signature(
    *,
    signing_secret: str,
    stripe_customer_id: str,
    expires_at: int,
    provided_signature: str,
    now_ts: int | None = None,
    max_ttl_seconds: int = 3600,
) -> bool:
    """Verify expiry window (with 10s clock skew) and constant-time HMAC-SHA256 digest."""
    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if expires_at < current_ts - 10:
        return False
    if expires_at > current_ts + max_ttl_seconds + 10:
        return False
    expected = compute_customer_token_signature(
        signing_secret,
        stripe_customer_id,
        expires_at,
    )
    return hmac.compare_digest(expected, provided_signature.strip().lower())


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
