"""stars and artist marks

Revision ID: 0031
Revises: 0030

Expand only: spin_entry gains stars (1 to 5) and missed, and artist gains the
owner's mark (favourite or blocked) with when it was set. The old verdict column
stays and is read as stars and marks (repositories/desk.load), so no row is
rewritten. The release before this one never reads the new columns, and no
table is added, so no grant.
"""

import sqlalchemy as sa

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column("spin_entry", sa.Column("stars", sa.SmallInteger()))
    op.add_column(
        "spin_entry",
        sa.Column("missed", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_check_constraint(
        "spin_entry_stars_check",
        "spin_entry",
        "stars BETWEEN 1 AND 5 AND NOT missed OR stars IS NULL",
    )
    op.add_column("artist", sa.Column("mark", sa.String(20)))
    op.add_column("artist", sa.Column("marked_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "artist_mark_check", "artist", "mark IN ('favourite', 'blocked')"
    )


def downgrade() -> None:
    op.drop_constraint("artist_mark_check", "artist", type_="check")
    op.drop_column("artist", "marked_at")
    op.drop_column("artist", "mark")
    op.drop_constraint("spin_entry_stars_check", "spin_entry", type_="check")
    op.drop_column("spin_entry", "missed")
    op.drop_column("spin_entry", "stars")
