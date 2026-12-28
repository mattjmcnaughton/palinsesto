"""row pins

Revision ID: 0037
Revises: 0036

Expand only: spin_entry gains pinned, so any album in a lineup can be pinned
in its place. The release before this one never reads it. Nothing is copied:
a session's stored opener and closer read as pinned entries until its next
lineup write clears them.
"""

import sqlalchemy as sa

from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "spin_entry",
        sa.Column("pinned", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("spin_entry", "pinned")
