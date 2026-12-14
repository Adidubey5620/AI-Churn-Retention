"""SQLAlchemy 2.x ORM models for Phase 4C commission attribution and ledger."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


class SavedAttribution(Base):
    """3-paid-cycle attribution record created on a verified retention save."""

    __tablename__ = "saved_attributions"
    __table_args__ = (
        Index("idx_saved_attributions_sub_status", "stripe_subscription_id", "status"),
        Index("idx_saved_attributions_tenant", "tenant_id"),
        Index("idx_saved_attributions_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    churn_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("churn_sessions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    stripe_customer_id: Mapped[str] = mapped_column(String(255), nullable=False)
    stripe_subscription_id: Mapped[str] = mapped_column(String(255), nullable=False)
    saved_outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    commission_rate_bps: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1000, server_default="1000"
    )
    cycles_total: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default="3"
    )
    cycles_billed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="ACTIVE", server_default="ACTIVE"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CommissionLedger(Base):
    """Idempotent per-invoice 10% commission ledger entry."""

    __tablename__ = "commission_ledger"
    __table_args__ = (
        Index("idx_commission_ledger_attribution", "attribution_id"),
        Index("idx_commission_ledger_tenant", "tenant_id"),
        Index("idx_commission_ledger_tenant_created", "tenant_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    attribution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("saved_attributions.id", ondelete="CASCADE"),
        nullable=False,
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    stripe_subscription_id: Mapped[str] = mapped_column(String(255), nullable=False)
    stripe_event_id: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    stripe_invoice_id: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="usd")
    invoice_paid_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    commission_rate_bps: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1000, server_default="1000"
    )
    commission_due_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    cycle_number: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=func.now(),
    )
