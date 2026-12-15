"""public profile

Revision ID: 0032
Revises: 0031

Expand only: workspace gains public_profile, the owner's setting for the public
page (on, address, name, sections). Empty means off. The release before this
one never reads it, and no table is added, so no grant.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.add_column(
        "workspace",
        sa.Column("public_profile", JSONB(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("workspace", "public_profile")
