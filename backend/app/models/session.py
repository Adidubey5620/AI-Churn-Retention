from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ChurnSession(Base):
    """Churn-rescue session ORM model."""

    __tablename__ = "churn_sessions"
    __table_args__ = (
        Index("idx_churn_sessions_tenant_created", "tenant_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    stripe_customer_id: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    stripe_subscription_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    subscription_tier: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    subscription_status: Mapped[str | None] = mapped_column(
        String(30), nullable=True, default=None
    )
    last_active_date: Mapped[date] = mapped_column(Date, nullable=False)
    monthly_spend_usd: Mapped[float] = mapped_column(Float, nullable=False)
    days_inactive: Mapped[int] = mapped_column(Integer, nullable=False)
    custom_context: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )
    intent: Mapped[str | None] = mapped_column(String(50), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    churn_reason_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    user_decision: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    stripe_action_taken: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    stripe_error_log: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default="ACTIVE"
    )
    exchange_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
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
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    messages: Mapped[list[SessionMessage]] = relationship(
        "SessionMessage", back_populates="session", cascade="all, delete-orphan"
    )


class SessionMessage(Base):
    """Individual message within a churn-rescue session."""

    __tablename__ = "session_messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("churn_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    gemini_raw: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    session: Mapped[ChurnSession] = relationship(
        "ChurnSession", back_populates="messages"
    )
