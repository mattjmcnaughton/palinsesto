"""session playlist ref

Revision ID: 0028
Revises: 0027

Expand only: spin_session.playlist_ref keeps the Spotify playlist a Send
created as soon as it exists, so a Send that fails partway fills that playlist
next time instead of creating another. `sent` still records only a Send that
finished. The release before this one never reads it; no table is added, so no
grant.
"""

import sqlalchemy as sa

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column("spin_session", sa.Column("playlist_ref", sa.Text()))


def downgrade() -> None:
    op.drop_column("spin_session", "playlist_ref")
