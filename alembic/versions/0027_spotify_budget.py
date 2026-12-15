"""spotify budget

Revision ID: 0027
Revises: 0026

Expand only: service_connection.blocked_until keeps Spotify's last Retry-After
so a restart or deploy honours it, and service_connection.spent counts Web API
requests per hour for Palinsesto's own daily budget. The release before this
one never reads either; no table is added, so no grant.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "service_connection",
        sa.Column("blocked_until", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "service_connection",
        sa.Column(
            "spent",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("service_connection", "spent")
    op.drop_column("service_connection", "blocked_until")
