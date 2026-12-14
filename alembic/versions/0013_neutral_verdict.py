"""neutral verdict

Revision ID: 0013
Revises: 0012

Expand only: the log entry verdict CHECK also allows 'neutral'. The release
before this one never writes it, and no table is added, so palinsesto_app
needs no new grant. Daily mix verdicts live in JSON and need no change.
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None
expand = True


def upgrade() -> None:
    op.drop_constraint("log_entry_verdict_check", "log_entry", type_="check")
    op.create_check_constraint(
        "log_entry_verdict_check",
        "log_entry",
        "verdict IN ('heavy', 'keep', 'neutral', 'pulled')",
    )


def downgrade() -> None:
    op.execute("UPDATE log_entry SET verdict = NULL WHERE verdict = 'neutral'")
    op.drop_constraint("log_entry_verdict_check", "log_entry", type_="check")
    op.create_check_constraint(
        "log_entry_verdict_check",
        "log_entry",
        "verdict IN ('heavy', 'keep', 'pulled')",
    )
