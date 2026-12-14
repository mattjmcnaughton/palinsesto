"""spin sessions

Revision ID: 0023
Revises: 0022

Expand only: new tables spin_session and spin_entry, which replace week,
log_entry and daily_mix, refine_turn for each session's Refine conversation,
and a send time on schedule. The release before
this one never reads them, and the old tables stay as they are, so it can
still roll back. `python -m palinsesto.copy_sessions` copies weeks and daily
mixes in; a later contract migration drops the old tables. palinsesto_app gets
read and write grants on its tables and their sequences.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None
expand = True

LANES = ("new_release", "first_play", "favourite", "kept_artist", "pick", "manual")
VERDICTS = ("favourite", "keep", "neutral", "not_for_me")


def identity():
    return [
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("uuid", sa.Uuid(), nullable=False, unique=True),
    ]


def one_of(column, values):
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})")


def upgrade() -> None:
    op.create_table(
        "spin_session",
        *identity(),
        sa.Column(
            "workspace_id",
            sa.BigInteger(),
            sa.ForeignKey("workspace.id"),
            nullable=False,
        ),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("name", sa.String(40), nullable=False, server_default=""),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("finalized_at", sa.DateTime(timezone=True)),
        sa.Column("sent", postgresql.JSONB()),
        sa.Column(
            "skipped", postgresql.ARRAY(sa.Uuid()), nullable=False, server_default="{}"
        ),
        sa.Column("brief", sa.Text(), nullable=False, server_default=""),
        sa.Column("opener_album_id", sa.Uuid()),
        sa.Column("closer_album_id", sa.Uuid()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "spin_session_workspace", "spin_session", ["workspace_id", "starts_on"]
    )
    op.create_index(
        "one_open_session",
        "spin_session",
        ["workspace_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_table(
        "spin_entry",
        *identity(),
        sa.Column(
            "session_id",
            sa.BigInteger(),
            sa.ForeignKey("spin_session.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "album_id", sa.BigInteger(), sa.ForeignKey("album.id"), nullable=False
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("lane", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("verdict", sa.String(20)),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("feature", sa.String(80)),
        one_of("lane", LANES),
        one_of("verdict", VERDICTS),
        sa.UniqueConstraint("session_id", "album_id"),
    )
    op.create_table(
        "refine_turn",
        *identity(),
        sa.Column(
            "session_id",
            sa.BigInteger(),
            sa.ForeignKey("spin_session.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(10), nullable=False, server_default="done"),
        sa.Column("error", sa.String(40)),
        sa.Column("draft", postgresql.JSONB()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        one_of("role", ("owner", "producer")),
        one_of("state", ("pending", "done", "failed")),
        sa.UniqueConstraint("session_id", "position"),
    )
    op.add_column("schedule", sa.Column("send_at", sa.Time()))
    op.add_column("schedule", sa.Column("last_sent_on", sa.Date()))
    op.execute(
        """
        DO $$ BEGIN
          IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'palinsesto_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE
              ON spin_session, spin_entry, refine_turn TO palinsesto_app;
            GRANT USAGE
              ON SEQUENCE spin_session_id_seq, spin_entry_id_seq, refine_turn_id_seq
              TO palinsesto_app;
          END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.drop_column("schedule", "last_sent_on")
    op.drop_column("schedule", "send_at")
    op.drop_table("refine_turn")
    op.drop_table("spin_entry")
    op.drop_table("spin_session")
