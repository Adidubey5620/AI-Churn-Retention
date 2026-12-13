from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import structlog
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.api.auth import router as auth_router
from app.api.connect import router as connect_router
from app.api.health import router as health_router
from app.api.portal import router as portal_router
from app.api.session import router as session_router
from app.api.webhook import router as webhook_router
from app.config import settings
from app.database import engine
from app.utils.errors import (
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)


def configure_structlog() -> None:
    """Configure structlog for JSON-based structured logging."""
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )


# Rate limiter — 10 requests/min per IP on session endpoints
limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage startup and shutdown lifecycle events."""
    logger = structlog.get_logger("lifespan")
    logger.info("application_startup", version="1.0.0")
    yield
    logger.info("application_shutdown")
    await engine.dispose()


def create_app() -> FastAPI:
    """FastAPI application factory."""
    configure_structlog()

    app = FastAPI(
        title="Churn-Rescue API",
        version="1.0.0",
        lifespan=lifespan,
    )

    # --- State ---
    app.state.limiter = limiter

    # --- Middleware ---
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.parsed_cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "OPTIONS"],
        allow_headers=["*"],
    )

    # --- Exception Handlers ---
    app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, generic_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

    # --- Rate limiting decorators on session routes ---
    # Applied via decorator in route module; limiter is attached to app.state

    # --- Routers ---
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(connect_router)
    app.include_router(portal_router)
    app.include_router(session_router)
    app.include_router(webhook_router)

    return app


app = create_app()
