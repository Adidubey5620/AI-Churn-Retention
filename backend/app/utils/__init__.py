from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ErrorResponse(BaseModel):
    """Structured error response returned by all error handlers."""

    model_config = ConfigDict(strict=True, frozen=True)

    error: str
    detail: str
    status_code: int
