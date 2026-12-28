"""keep all week

Revision ID: 0036
Revises: 0035

Expand only: album.again also takes `week` (Keep all week), which keeps the
album in every lineup Generate builds for the 7 days from again_on. The check
constraint widens and no data moves, so the release before this one keeps
working until something writes `week`. Rolling back past this release after
that needs the downgrade, which clears those marks. No table, so no grant.
"""

from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.drop_constraint("album_again_check", "album", type_="check")
    op.create_check_constraint(
        "album_again_check", "album", "again IN ('soon', 'must', 'week')"
    )


def downgrade() -> None:
    op.execute("UPDATE album SET again = NULL, again_on = NULL WHERE again = 'week'")
    op.drop_constraint("album_again_check", "album", type_="check")
    op.create_check_constraint(
        "album_again_check", "album", "again IN ('soon', 'must')"
    )
