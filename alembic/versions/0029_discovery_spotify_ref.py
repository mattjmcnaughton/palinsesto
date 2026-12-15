"""discovery spotify ref

Revision ID: 0029
Revises: 0028

Expand only: discovery.spotify_ref keeps the Spotify album MusicBrainz links a
Discover card to, so the card can play Spotify's own player. The release
before this one never reads it; no table is added, so no grant.
"""

import sqlalchemy as sa

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column("discovery", sa.Column("spotify_ref", sa.String(100)))


def downgrade() -> None:
    op.drop_column("discovery", "spotify_ref")
