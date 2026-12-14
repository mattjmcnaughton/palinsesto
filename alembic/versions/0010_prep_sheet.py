"""prep sheet

Revision ID: 0010
Revises: 0009

Expand only: a new prep_sheet table for the Monday prep sheet the Producer
writes overnight. The release before this one never reads it. palinsesto_app
gets read and write grants on the table and its sequence.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.create_table(
        "prep_sheet",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("uuid", sa.Uuid(), nullable=False, unique=True),
        sa.Column(
            "workspace_id",
            sa.BigInteger(),
            sa.ForeignKey("workspace.id"),
            nullable=False,
        ),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("state", sa.String(20), nullable=False, server_default="preparing"),
        sa.Column("content", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("model", sa.String(120)),
        sa.Column("cost_usd", sa.Numeric(10, 6)),
        sa.Column("error", sa.String(60)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("ready_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "state IN ('preparing', 'ready', 'failed')", name="prep_sheet_state_check"
        ),
        sa.UniqueConstraint("workspace_id", "starts_on"),
    )
    op.execute(
        """
        DO $$ BEGIN
          IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'palinsesto_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON prep_sheet TO palinsesto_app;
            GRANT USAGE ON SEQUENCE prep_sheet_id_seq TO palinsesto_app;
          END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.drop_table("prep_sheet")
