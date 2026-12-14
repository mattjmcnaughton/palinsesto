"""features

Revision ID: 0011
Revises: 0010

Expand only: a nullable Feature title on log entries. Adjacent entries with
the same title are one Feature, a themed block such as a label hour. The
release before this one never reads or writes the column. No new table, so
palinsesto_app needs no new grant.
"""

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column("log_entry", sa.Column("feature", sa.String(80)))


def downgrade() -> None:
    op.drop_column("log_entry", "feature")
