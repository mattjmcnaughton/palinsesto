"""discovery

Revision ID: 0021
Revises: 0020

Expand only: a new discovery table for the Discover screen. The release before
this one never reads it. palinsesto_app gets read and write grants on the
table and its sequence.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.create_table(
        "discovery",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("uuid", sa.Uuid(), nullable=False, unique=True),
        sa.Column(
            "workspace_id",
            sa.BigInteger(),
            sa.ForeignKey("workspace.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("mbid", sa.String(36), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("artists", postgresql.JSONB(), nullable=False),
        sa.Column("first_release", sa.String(10), nullable=False),
        sa.Column("genre", sa.String(80), nullable=False),
        sa.Column("tracks", sa.Integer(), nullable=False),
        sa.Column("seconds", sa.Integer(), nullable=False),
        sa.Column("image_url", sa.String(500)),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source", sa.String(200), nullable=False),
        sa.Column("source_url", sa.String(500)),
        sa.Column("via", sa.String(20), nullable=False),
        sa.Column("state", sa.String(20), nullable=False, server_default="waiting"),
        sa.Column(
            "album_id",
            sa.BigInteger(),
            sa.ForeignKey("album.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "created_album", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("state IN ('waiting', 'interested', 'passed')"),
        sa.CheckConstraint("via IN ('web', 'similar')"),
        sa.UniqueConstraint("workspace_id", "mbid"),
    )
    op.execute(
        """
        DO $$ BEGIN
          IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'palinsesto_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON discovery TO palinsesto_app;
            GRANT USAGE ON SEQUENCE discovery_id_seq TO palinsesto_app;
          END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.drop_table("discovery")
