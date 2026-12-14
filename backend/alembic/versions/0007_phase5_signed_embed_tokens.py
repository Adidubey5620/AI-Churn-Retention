"""Phase 5 Step 5.6c — add Tenant signing secret columns for HMAC customer embed tokens."""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_phase5_signed_embed_tokens"
down_revision: Union[str, None] = "0006_phase5_hardening_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("signing_secret_encrypted", sa.Text(), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column("signing_secret_prefix", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column(
            "require_signed_customer_tokens",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )


def downgrade() -> None:
    op.drop_column("tenants", "require_signed_customer_tokens")
    op.drop_column("tenants", "signing_secret_prefix")
    op.drop_column("tenants", "signing_secret_encrypted")
