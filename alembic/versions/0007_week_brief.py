"""week brief

Revision ID: 0007
Revises: 0005

Expand only: one line of mood on each week, which the Producer reads beside
the guidance and sliders. The release before this one never reads the column
and keeps working. No new table, so palinsesto_app needs no new grant.
"""

import sqlalchemy as sa

from alembic import op

revision = "0007"
down_revision = "0005"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "week", sa.Column("brief", sa.Text(), nullable=False, server_default="")
    )


def downgrade() -> None:
    op.drop_column("week", "brief")
