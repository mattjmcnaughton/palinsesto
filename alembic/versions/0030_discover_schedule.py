"""discover schedule

Revision ID: 0030
Revises: 0029

Expand only: the schedule kind CHECK also allows 'discover', the Discover
schedule that starts a batch on the owner's days. The release before this one
never writes it, and no table is added, so palinsesto_app needs no new grant.
"""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.drop_constraint("schedule_kind_check", "schedule", type_="check")
    op.create_check_constraint(
        "schedule_kind_check",
        "schedule",
        "kind IN ('daily_mix', 'discover', 'library_sync', 'genre_tagging')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM schedule WHERE kind = 'discover'")
    op.drop_constraint("schedule_kind_check", "schedule", type_="check")
    op.create_check_constraint(
        "schedule_kind_check",
        "schedule",
        "kind IN ('daily_mix', 'library_sync', 'genre_tagging')",
    )
