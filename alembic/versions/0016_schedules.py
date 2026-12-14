"""schedules

Revision ID: 0016
Revises: 0015

Expand only: a new schedule table for automatic daily mixes, library syncs
and genre tagging. The release before this one never reads it, and a missing
row means off. palinsesto_app gets read and write grants on the table and its
sequence.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.create_table(
        "schedule",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("uuid", sa.Uuid(), nullable=False, unique=True),
        sa.Column(
            "workspace_id",
            sa.BigInteger(),
            sa.ForeignKey("workspace.id"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("weekdays", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("at", sa.Time(), nullable=False),
        sa.Column(
            "saved_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_run_on", sa.Date()),
        sa.Column("outcome", sa.String(20)),
        sa.Column("error", sa.String(80)),
        sa.Column(
            "detail",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "kind IN ('daily_mix', 'library_sync', 'genre_tagging')",
            name="schedule_kind_check",
        ),
        sa.CheckConstraint(
            "weekdays BETWEEN 0 AND 127", name="schedule_weekdays_check"
        ),
        sa.UniqueConstraint("workspace_id", "kind"),
    )
    op.execute(
        """
        DO $$ BEGIN
          IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'palinsesto_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON schedule TO palinsesto_app;
            GRANT USAGE ON SEQUENCE schedule_id_seq TO palinsesto_app;
          END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.drop_table("schedule")
