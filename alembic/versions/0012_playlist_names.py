"""playlist names

Revision ID: 0012
Revises: 0011

Expand only: the owner's name templates for sent playlists. The release
before this one never reads the column, and an empty object means the
defaults, which are the names that release gives. No new table, so
palinsesto_app needs no new grant.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "workspace",
        sa.Column(
            "playlist_names", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
    )


def downgrade() -> None:
    op.drop_column("workspace", "playlist_names")
