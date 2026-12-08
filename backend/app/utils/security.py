from __future__ import annotations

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
    return bcrypt.checkpw(api_key.encode("utf-8"), hashed.encode("utf-8"))


async def get_current_tenant(
    x_api_key: str = Header(..., alias="X-Api-Key"),
    db: AsyncSession = Depends(get_db),
) -> Tenant:
    """FastAPI dependency: extract X-Api-Key header, look up tenant, return or 401."""
    result = await db.execute(select(Tenant))
    tenants = result.scalars().all()

    for tenant in tenants:
        if verify_api_key(x_api_key, tenant.api_key_hash):
            logger.info("tenant_authenticated", tenant_id=str(tenant.id))
            return tenant

    logger.warning("tenant_auth_failed", reason="no_matching_api_key")
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing API key",
    )
