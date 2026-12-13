"""One independent playlist per calendar day."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.add_column(
        "workspace",
        sa.Column(
            "mix_settings", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
    )
    op.create_table(
        "daily_mix",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("uuid", sa.Uuid(), nullable=False, unique=True),
        sa.Column(
            "workspace_id",
            sa.BigInteger(),
            sa.ForeignKey("workspace.id"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("album_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("sent", postgresql.JSONB()),
        sa.UniqueConstraint("workspace_id", "day"),
    )


def downgrade() -> None:
    op.drop_table("daily_mix")
    op.drop_column("workspace", "mix_settings")
