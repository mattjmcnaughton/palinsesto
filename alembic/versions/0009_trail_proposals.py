"""trail proposals

Revision ID: 0009
Revises: 0008

Expand only: proposals may come from the Trails job (interface 'trails').
The release before this one never writes one, and reads any interface. No new
table, so palinsesto_app needs no new grant.
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None
expand = True

WITH = "interface IN ('producer', 'mcp', 'api', 'trails')"
WITHOUT = "interface IN ('producer', 'mcp', 'api')"


def upgrade() -> None:
    op.drop_constraint("proposal_interface_check", "proposal", type_="check")
    op.create_check_constraint("proposal_interface_check", "proposal", WITH)


def downgrade() -> None:
    op.execute("DELETE FROM proposal WHERE interface = 'trails'")
    op.drop_constraint("proposal_interface_check", "proposal", type_="check")
    op.create_check_constraint("proposal_interface_check", "proposal", WITHOUT)
