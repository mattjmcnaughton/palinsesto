"""access requests

Revision ID: 0033
Revises: 0032

Expand only: adds access_request, the emails left with Request access on the
signed-out page. The release before this one never reads it. Grant
palinsesto_app SELECT, INSERT, DELETE on it and USAGE on its identity sequence.
"""

import sqlalchemy as sa

from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.create_table(
        "access_request",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("uuid", sa.Uuid(), nullable=False, unique=True),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.execute(
        """
        DO $$ BEGIN
          IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'palinsesto_app') THEN
            GRANT SELECT, INSERT, DELETE ON access_request TO palinsesto_app;
            GRANT USAGE ON SEQUENCE access_request_id_seq TO palinsesto_app;
          END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.drop_table("access_request")
