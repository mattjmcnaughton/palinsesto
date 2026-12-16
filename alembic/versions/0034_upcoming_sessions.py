"""upcoming sessions

Revision ID: 0034
Revises: 0033

Expand only: a new upcoming_session table holds the brief and Tune the owner
writes for a day ahead, and spin_session gains a nullable tune, the day's own
Tune sliders. The release before this one never reads either. palinsesto_app
gets read and write grants on the table and its sequence.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column("spin_session", sa.Column("tune", JSONB()))
    op.create_table(
        "upcoming_session",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("uuid", sa.Uuid(), nullable=False, unique=True),
        sa.Column(
            "workspace_id",
            sa.BigInteger(),
            sa.ForeignKey("workspace.id"),
            nullable=False,
        ),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("brief", sa.Text(), nullable=False, server_default=""),
        sa.Column("tune", JSONB()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("workspace_id", "starts_on"),
    )
    op.execute(
        """
        DO $$ BEGIN
          IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'palinsesto_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON upcoming_session TO palinsesto_app;
            GRANT USAGE ON SEQUENCE upcoming_session_id_seq TO palinsesto_app;
          END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.drop_table("upcoming_session")
    op.drop_column("spin_session", "tune")
