"""up next

Revision ID: 0022
Revises: 0021

Expand only: two defaulted columns. pick.up_next marks a Pick that goes on the
next lineup Auto-fill or Generate builds (Discover's Interested sets it), and
workspace.discover_guidance is what the owner asks Discover for. The release
before this one never reads them, and no table is added, so palinsesto_app
needs no new grant.
"""

import sqlalchemy as sa

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "pick",
        sa.Column("up_next", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "workspace",
        sa.Column("discover_guidance", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("workspace", "discover_guidance")
    op.drop_column("pick", "up_next")
