"""Phase 5 Step 5.6b — add composite and lookup indexes for runtime scalability."""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_phase5_hardening_indexes"
down_revision: Union[str, None] = "0005_phase5_founder_portal"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "idx_tenants_api_key_prefix",
        "tenants",
        ["api_key_prefix"],
    )
    op.create_index(
        "idx_tenants_billing_subscription_id",
        "tenants",
        ["billing_subscription_id"],
    )
    op.create_index(
        "idx_churn_sessions_tenant_created",
        "churn_sessions",
        ["tenant_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_saved_attributions_tenant_status",
        "saved_attributions",
        ["tenant_id", "status"],
    )
    op.create_index(
        "idx_commission_ledger_tenant_created",
        "commission_ledger",
        ["tenant_id", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("idx_commission_ledger_tenant_created", table_name="commission_ledger")
    op.drop_index("idx_saved_attributions_tenant_status", table_name="saved_attributions")
    op.drop_index("idx_churn_sessions_tenant_created", table_name="churn_sessions")
    op.drop_index("idx_tenants_billing_subscription_id", table_name="tenants")
    op.drop_index("idx_tenants_api_key_prefix", table_name="tenants")
