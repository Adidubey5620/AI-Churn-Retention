"""Initial migration — creates all V1 tables and extensions.

Creates:
- pgvector extension (reserved for V2 similarity search)
- uuid-ossp extension
- tenants table
- churn_sessions table
- session_messages table
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Enable extensions
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"')

    # --- tenants ---
    op.create_table(
        "tenants",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column("company_name", sa.String(255), nullable=False),
        sa.Column("api_key_hash", sa.String(255), nullable=False, unique=True),
        sa.Column(
            "allowed_origins",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("stripe_connect", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_unique_constraint(
        "uq_tenants_api_key_hash", "tenants", ["api_key_hash"]
    )

    # --- churn_sessions ---
    op.create_table(
        "churn_sessions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stripe_customer_id", sa.String(255), nullable=False),
        sa.Column("stripe_subscription_id", sa.String(255), nullable=True),
        sa.Column("subscription_tier", sa.String(100), nullable=False),
        sa.Column("last_active_date", sa.Date(), nullable=False),
        sa.Column("monthly_spend_usd", sa.Numeric(10, 2), nullable=False),
        sa.Column("days_inactive", sa.Integer(), nullable=False),
        sa.Column(
            "custom_context",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=True,
            server_default="{}",
        ),
        # AI classification
        sa.Column("intent", sa.String(50), nullable=True),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("churn_reason_summary", sa.Text(), nullable=True),
        # Outcome
        sa.Column("user_decision", sa.String(20), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=True),
        sa.Column("stripe_action_taken", sa.Text(), nullable=True),
        sa.Column(
            "stripe_error_log",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=True,
        ),
        # Status
        sa.Column(
            "status",
            sa.String(30),
            nullable=False,
            server_default="ACTIVE",
        ),
        sa.Column("exchange_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_sessions_tenant", "churn_sessions", ["tenant_id"])
    op.create_index("idx_sessions_status", "churn_sessions", ["status"])
    op.create_index(
        "idx_sessions_stripe_customer", "churn_sessions", ["stripe_customer_id"]
    )

    # --- session_messages ---
    op.create_table(
        "session_messages",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("churn_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "gemini_raw",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("idx_messages_session", "session_messages", ["session_id"])


def downgrade() -> None:
    op.drop_table("session_messages")
    op.drop_index("idx_sessions_stripe_customer", table_name="churn_sessions")
    op.drop_index("idx_sessions_status", table_name="churn_sessions")
    op.drop_index("idx_sessions_tenant", table_name="churn_sessions")
    op.drop_table("churn_sessions")
    op.drop_constraint("uq_tenants_api_key_hash", "tenants", type_="unique")
    op.drop_table("tenants")
