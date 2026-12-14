"""job runs, granted spotify scopes and an open genre list

Revision ID: 0003
Revises: 0002

Expand only: the release before this one keeps working on this schema.
listening_signals stays until a later contract migration drops it.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None
expand = True

GENRE_SLUG = "genre ~ '^[a-z0-9]+(-[a-z0-9]+)*$'"
FIXED_GENRES = (
    "genre IN ('jazz', 'electronic', 'rnb', 'rock', 'folk', 'ambient', "
    "'hiphop', 'unsorted')"
)


def upgrade() -> None:
    op.create_table(
        "job_run",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=80), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("credential_kind", sa.String(length=20), nullable=True),
        sa.Column("credential_uuid", sa.Uuid(), nullable=True),
        sa.Column(
            "state", sa.String(length=20), server_default="queued", nullable=False
        ),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claims", sa.Integer(), server_default="0", nullable=False),
        sa.Column("steps", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "counts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "cursor",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(state = 'running') = (claimed_at IS NOT NULL)",
            name="job_run_lease_check",
        ),
        sa.CheckConstraint(
            "state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="job_run_state_check",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"]),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspace.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        "job_run_active",
        "job_run",
        ["workspace_id", "kind"],
        unique=True,
        postgresql_where=sa.text("state IN ('queued', 'running')"),
    )
    op.add_column(
        "service_connection", sa.Column("scopes", sa.String(length=500), nullable=True)
    )
    # Let the genre list grow: any lowercase slug, not the fixed seven.
    op.drop_constraint("album_genre_check", "album", type_="check")
    op.alter_column(
        "album",
        "genre",
        type_=sa.String(length=80),
        existing_type=sa.String(length=20),
        existing_nullable=False,
    )
    op.create_check_constraint("album_genre_check", "album", GENRE_SLUG)


def downgrade() -> None:
    # Fails if an album already has a genre outside the fixed seven.
    op.drop_constraint("album_genre_check", "album", type_="check")
    op.alter_column(
        "album",
        "genre",
        type_=sa.String(length=20),
        existing_type=sa.String(length=80),
        existing_nullable=False,
    )
    op.create_check_constraint("album_genre_check", "album", FIXED_GENRES)
    op.drop_column("service_connection", "scopes")
    op.drop_index("job_run_active", table_name="job_run")
    op.drop_table("job_run")
