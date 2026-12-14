"""In-memory slowapi rate limiter shared across FastAPI routers (Step 5.6b)."""

from __future__ import annotations

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings


def rate_limit_key(request: Request) -> str:
    """Key requests by client IP combined with non-secret X-Api-Key prefix when present."""
    ip = get_remote_address(request)
    api_key = request.headers.get("X-Api-Key") or request.headers.get("x-api-key")
    if api_key:
        prefix = api_key.strip()[:16]
        if prefix:
            return f"{ip}:{prefix}"
    return ip


limiter = Limiter(
    key_func=rate_limit_key,
    enabled=settings.RATE_LIMIT_ENABLED,
)
