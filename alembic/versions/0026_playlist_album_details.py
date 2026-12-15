"""playlist album details

Revision ID: 0026
Revises: 0025

Expand only: spotify_playlist.details keeps, per album on a playlist, the
title, lead artist and track count Spotify's playlist pages already return, so
library sync can search MusicBrainz for an album without a Spotify link there.
The release before this one never reads it; no table is added, so no grant.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "spotify_playlist",
        sa.Column(
            "details",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("spotify_playlist", "details")
