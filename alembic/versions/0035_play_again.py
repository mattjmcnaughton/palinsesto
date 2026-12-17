"""play again soon and must include

Revision ID: 0035
Revises: 0034

Expand only: album gains `again`, the owner's ask that it come back, `soon`
(Play again soon) or `must` (Must include), and `again_on`, the day it was
asked. Closing a session clears both for its albums. The release before this
one never reads them, and no table is added, so no grant.
"""

import sqlalchemy as sa

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column("album", sa.Column("again", sa.String(10)))
    op.add_column("album", sa.Column("again_on", sa.Date()))
    op.create_check_constraint(
        "album_again_check", "album", "again IN ('soon', 'must')"
    )


def downgrade() -> None:
    op.drop_constraint("album_again_check", "album", type_="check")
    op.drop_column("album", "again_on")
    op.drop_column("album", "again")
