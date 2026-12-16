"""SQLAlchemy 2.x ORM model for authenticated Clerk founder dashboard users (Phase 5)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


class FounderUser(Base):
    """Authenticated Clerk dashboard user belonging to a single Tenant."""

    __tablename__ = "founder_users"
    __table_args__ = (
        Index("idx_founder_users_tenant", "tenant_id"),
        Index("idx_founder_users_clerk_user_id", "clerk_user_id", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    clerk_user_id: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None
    )
    role: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="OWNER",
        server_default=text("'OWNER'"),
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
