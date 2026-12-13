"""Phase 5 — add founder_users (Clerk auth) and Tenant Connect/billing columns."""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_phase5_founder_portal"
down_revision: Union[str, None] = "0004_phase4c_commission_ledger"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("api_key_prefix", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column("stripe_account_id", sa.String(length=255), nullable=True),
    )
    op.create_unique_constraint(
        "uq_tenants_stripe_account_id", "tenants", ["stripe_account_id"]
    )
    op.add_column(
        "tenants",
        sa.Column(
            "stripe_connect_status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'NOT_CONNECTED'"),
        ),
    )
    op.add_column(
        "tenants",
        sa.Column("billing_customer_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column("billing_subscription_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column(
            "billing_status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'INACTIVE'"),
        ),
    )

    op.create_table(
        "founder_users",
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
            "clerk_user_id",
            sa.String(length=255),
            nullable=False,
            unique=True,
        ),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=True),
        sa.Column(
            "role",
            sa.String(length=30),
            nullable=False,
            server_default=sa.text("'OWNER'"),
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
    op.create_index("idx_founder_users_tenant", "founder_users", ["tenant_id"])
    op.create_index(
        "idx_founder_users_clerk_user_id",
        "founder_users",
        ["clerk_user_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("idx_founder_users_clerk_user_id", table_name="founder_users")
    op.drop_index("idx_founder_users_tenant", table_name="founder_users")
    op.drop_table("founder_users")

    op.drop_column("tenants", "billing_status")
    op.drop_column("tenants", "billing_subscription_id")
    op.drop_column("tenants", "billing_customer_id")
    op.drop_column("tenants", "stripe_connect_status")
    op.drop_constraint("uq_tenants_stripe_account_id", "tenants", type_="unique")
    op.drop_column("tenants", "stripe_account_id")
    op.drop_column("tenants", "api_key_prefix")
