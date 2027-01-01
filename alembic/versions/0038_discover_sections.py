"""discover sections

Revision ID: 0038
Revises: 0037

Expand only: discovery gains section (your_artists or new_artists) and seed,
the artist whose ListenBrainz neighbours led to a card, so Discover keeps one
waiting card per seed. The release before this one never reads them; cards
already waiting read as New artists.
"""

import sqlalchemy as sa

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "discovery",
        sa.Column(
            "section", sa.String(20), nullable=False, server_default="new_artists"
        ),
    )
    op.add_column("discovery", sa.Column("seed", sa.String(300)))
    op.create_check_constraint(
        "discovery_section_check",
        "discovery",
        "section IN ('your_artists', 'new_artists')",
    )


def downgrade() -> None:
    op.drop_constraint("discovery_section_check", "discovery")
    op.drop_column("discovery", "seed")
    op.drop_column("discovery", "section")
