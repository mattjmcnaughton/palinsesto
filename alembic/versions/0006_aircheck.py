"""aircheck: verdicts and notes on daily mixes

Revision ID: 0006
Revises: 0007

Expand only: one column with a default on an existing table, so
palinsesto_app needs no new grant and the release before this one keeps
working. `marks` maps an album UUID to {verdict, note}.

0007 (the week brief) landed first, so this revision follows it: the chain
is 0005, 0007, 0006.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0006"
down_revision = "0007"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "daily_mix",
        sa.Column("marks", postgresql.JSONB(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("daily_mix", "marks")
