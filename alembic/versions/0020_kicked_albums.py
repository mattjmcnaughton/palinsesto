"""kicked albums

Revision ID: 0020
Revises: 0016

Expand only: two nullable date columns on album and a CHECK that only reads
them. The release before this one never reads or writes them, and no table is
added, so palinsesto_app needs no new grant. 0017 to 0019 are claimed by
work not yet written; whichever lands next revises 0020.
"""

import sqlalchemy as sa

from alembic import op

revision = "0020"
down_revision = "0016"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column("album", sa.Column("kicked_on", sa.Date(), nullable=True))
    op.add_column("album", sa.Column("kicked_until", sa.Date(), nullable=True))
    op.create_check_constraint(
        "album_kick_check", "album", "kicked_until IS NULL OR kicked_until > kicked_on"
    )


def downgrade() -> None:
    op.drop_constraint("album_kick_check", "album", type_="check")
    op.drop_column("album", "kicked_until")
    op.drop_column("album", "kicked_on")
