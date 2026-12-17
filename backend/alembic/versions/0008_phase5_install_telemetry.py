"""Phase 5 Step 5.13 — add Tenant install diagnostic telemetry columns."""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_phase5_install_telemetry"
down_revision: Union[str, None] = "0007_phase5_signed_embed_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("last_install_error_code", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column("last_install_error_message", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column("last_install_error_origin", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "tenants",
        sa.Column("last_install_error_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenants", "last_install_error_at")
    op.drop_column("tenants", "last_install_error_origin")
    op.drop_column("tenants", "last_install_error_message")
    op.drop_column("tenants", "last_install_error_code")
