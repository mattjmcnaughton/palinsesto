"""opener and closer slots on weeks and daily mixes

Revision ID: 0008
Revises: 0006

Expand only: four nullable album UUID columns for the pinned opener and
closer of each week and daily mix. No new table, so palinsesto_app needs no new
grant. The release before this one never reads or writes them.
"""

import sqlalchemy as sa

from alembic import op

revision = "0008"
down_revision = "0006"
branch_labels = None
depends_on = None
expand = True

COLUMNS = ("opener_album_id", "closer_album_id")
TABLES = ("week", "daily_mix")


def upgrade() -> None:
    for table in TABLES:
        for column in COLUMNS:
            op.add_column(table, sa.Column(column, sa.Uuid(), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        for column in COLUMNS:
            op.drop_column(table, column)
