"""drop listening signals

Revision ID: 0025
Revises: 0024

Contract: drops listening_signals, which library sync stopped writing and
nothing has read since 0003. The release before this one never touches it, but
as a contract migration it fails that release's readiness: deploy right after.
The downgrade recreates the table empty; its one row is gone, as the owner
asked.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None
expand = False


def upgrade() -> None:
    op.drop_table("listening_signals")


def downgrade() -> None:
    op.create_table(
        "listening_signals",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspace.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
        sa.UniqueConstraint("workspace_id"),
    )
