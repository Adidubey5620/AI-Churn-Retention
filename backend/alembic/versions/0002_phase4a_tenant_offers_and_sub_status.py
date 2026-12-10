"""Phase 4A — add Lite tier & trial extension config to tenants + subscription_status to churn_sessions."""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_phase4a_tenant_offers"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("lite_price_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column("lite_plan_name", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column(
            "lite_plan_price_usd",
            sa.Numeric(precision=10, scale=2),
            nullable=True,
        ),
    )
    op.add_column(
        "tenants",
        sa.Column("onboarding_url", sa.Text(), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column(
            "max_trial_extension_days",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("21"),
        ),
    )
    op.add_column(
        "churn_sessions",
        sa.Column("subscription_status", sa.String(length=30), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("churn_sessions", "subscription_status")
    op.drop_column("tenants", "max_trial_extension_days")
    op.drop_column("tenants", "onboarding_url")
    op.drop_column("tenants", "lite_plan_price_usd")
    op.drop_column("tenants", "lite_plan_name")
    op.drop_column("tenants", "lite_price_id")
