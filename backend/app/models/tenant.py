from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    ARRAY,
    Boolean,
    DateTime,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Tenant(Base):
    """Tenant ORM model — each tenant holds an API key for the embed snippet."""

    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    api_key_hash: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    allowed_origins: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    stripe_connect: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    lite_price_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None
    )
    lite_plan_name: Mapped[str | None] = mapped_column(
        String(100), nullable=True, default=None
    )
    lite_plan_price_usd: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2), nullable=True, default=None
    )
    onboarding_url: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    max_trial_extension_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=21, server_default="21"
    )
    offer_policy: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
