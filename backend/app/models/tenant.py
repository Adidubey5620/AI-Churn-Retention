from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    ARRAY,
    Boolean,
    DateTime,
    Index,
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
    __table_args__ = (
        Index("idx_tenants_api_key_prefix", "api_key_prefix"),
        Index("idx_tenants_billing_subscription_id", "billing_subscription_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    api_key_hash: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    api_key_prefix: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    signing_secret_encrypted: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    signing_secret_prefix: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    require_signed_customer_tokens: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    allowed_origins: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    stripe_connect: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    stripe_account_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, unique=True, default=None
    )
    stripe_connect_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="NOT_CONNECTED",
        server_default=text("'NOT_CONNECTED'"),
    )
    billing_customer_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None
    )
    billing_subscription_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None
    )
    billing_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="INACTIVE",
        server_default=text("'INACTIVE'"),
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
    last_install_error_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    last_install_error_message: Mapped[str | None] = mapped_column(
        String(500), nullable=True, default=None
    )
    last_install_error_origin: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None
    )
    last_install_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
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
