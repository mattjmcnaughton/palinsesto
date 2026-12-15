"""drop weeks and daily mixes

Revision ID: 0024
Revises: 0023

Contract: drops week, log_entry and daily_mix, which spin sessions replaced in
0023 and `copy_sessions` copied from. The release before this one still reads
them, so it fails readiness until this release is deployed: deploy right after.
There is no downgrade; restore from Neon's restore window instead.
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None
expand = False


def upgrade() -> None:
    op.drop_table("log_entry")
    op.drop_table("week")
    op.drop_table("daily_mix")


def downgrade() -> None:
    raise NotImplementedError("0024 dropped data; restore the database instead.")
