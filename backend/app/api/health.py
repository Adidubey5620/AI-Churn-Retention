from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.database import get_db

logger = structlog.get_logger(__name__)
router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Health check response."""

    model_config = ConfigDict(strict=True, frozen=True)

    status: str


@router.api_route("/health", methods=["GET", "HEAD"], response_model=HealthResponse)
@router.api_route("/api/health", methods=["GET", "HEAD"], response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Zero-DB liveness probe — keeps Render warm without waking Neon Postgres."""
    return HealthResponse(status="ok")


@router.get("/health/ready", response_model=HealthResponse)
async def readiness_check(db: AsyncSession = Depends(get_db)) -> HealthResponse:
    """Database readiness probe — verifies Neon Postgres connectivity via SELECT 1."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.error("health_readiness_db_failed", error=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database readiness check failed.",
        ) from exc
    return HealthResponse(status="ok")
