"""Phase 4C — create saved_attributions and commission_ledger tables."""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_phase4c_commission_ledger"
down_revision: Union[str, None] = "0003_phase4a4_offer_policy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "saved_attributions",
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
        sa.Column(
            "churn_session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("churn_sessions.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("stripe_customer_id", sa.String(length=255), nullable=False),
        sa.Column("stripe_subscription_id", sa.String(length=255), nullable=False),
        sa.Column("saved_outcome", sa.String(length=20), nullable=False),
        sa.Column(
            "commission_rate_bps",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1000"),
        ),
        sa.Column(
            "cycles_total",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("3"),
        ),
        sa.Column(
            "cycles_billed",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'ACTIVE'"),
        ),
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
    op.create_index(
        "idx_saved_attributions_sub_status",
        "saved_attributions",
        ["stripe_subscription_id", "status"],
    )
    op.create_index(
        "idx_saved_attributions_tenant",
        "saved_attributions",
        ["tenant_id"],
    )

    op.create_table(
        "commission_ledger",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "attribution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("saved_attributions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stripe_subscription_id", sa.String(length=255), nullable=False),
        sa.Column(
            "stripe_event_id",
            sa.String(length=255),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "stripe_invoice_id",
            sa.String(length=255),
            nullable=False,
            unique=True,
        ),
        sa.Column("currency", sa.String(length=10), nullable=False),
        sa.Column("invoice_paid_cents", sa.Integer(), nullable=False),
        sa.Column(
            "commission_rate_bps",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1000"),
        ),
        sa.Column("commission_due_cents", sa.Integer(), nullable=False),
        sa.Column("cycle_number", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index(
        "idx_commission_ledger_attribution",
        "commission_ledger",
        ["attribution_id"],
    )
    op.create_index(
        "idx_commission_ledger_tenant",
        "commission_ledger",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_commission_ledger_tenant", table_name="commission_ledger")
    op.drop_index("idx_commission_ledger_attribution", table_name="commission_ledger")
    op.drop_table("commission_ledger")

    op.drop_index("idx_saved_attributions_tenant", table_name="saved_attributions")
    op.drop_index("idx_saved_attributions_sub_status", table_name="saved_attributions")
    op.drop_table("saved_attributions")
