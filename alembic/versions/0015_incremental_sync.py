"""incremental, paced library sync

Revision ID: 0015
Revises: 0013

Expand only: the release before this one never reads the new columns or
tables. Grants palinsesto_app on the two new tables, as 0004 does.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0015"
down_revision = "0013"
branch_labels = None
depends_on = None
expand = True

NEW = ("spotify_playlist", "spotify_sync_import")


def identity():
    return [
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
    ]


def upgrade() -> None:
    op.add_column(
        "job_run", sa.Column("not_before", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "service_connection",
        sa.Column("saved_through", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "spotify_playlist",
        *identity(),
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("playlist_id", sa.String(length=64), nullable=False),
        sa.Column("snapshot_id", sa.String(length=200), nullable=False),
        sa.Column("albums", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspace.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
        sa.UniqueConstraint("workspace_id", "playlist_id"),
    )
    op.create_table(
        "spotify_sync_import",
        *identity(),
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("job_run_id", sa.BigInteger(), nullable=False),
        sa.Column("album_id", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspace.id"]),
        sa.ForeignKeyConstraint(["job_run_id"], ["job_run.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["album_id"], ["album.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        "spotify_sync_import_run", "spotify_sync_import", ["job_run_id", "id"]
    )
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = "
        "'palinsesto_app') THEN "
        + " ".join(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO palinsesto_app; "
            f"GRANT USAGE ON SEQUENCE {t}_id_seq TO palinsesto_app;"
            for t in NEW
        )
        + " END IF; END $$"
    )


def downgrade() -> None:
    op.drop_index("spotify_sync_import_run", table_name="spotify_sync_import")
    op.drop_table("spotify_sync_import")
    op.drop_table("spotify_playlist")
    op.drop_column("service_connection", "saved_through")
    op.drop_column("job_run", "not_before")
