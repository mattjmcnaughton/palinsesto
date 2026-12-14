"""musicbrainz service links

Revision ID: 0005
Revises: 0004

Expand only: a wider service CHECK so albums and artists can carry their
MusicBrainz IDs. No new table, so palinsesto_app needs no new grant. The
release before this one never writes a musicbrainz link and keeps working.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None
expand = True

WITH = "service IN ('spotify', 'apple', 'tidal', 'bandcamp', 'musicbrainz')"
WITHOUT = "service IN ('spotify', 'apple', 'tidal', 'bandcamp')"


def upgrade() -> None:
    op.drop_constraint("service_link_service_check", "service_link", type_="check")
    op.create_check_constraint("service_link_service_check", "service_link", WITH)


def downgrade() -> None:
    op.execute("DELETE FROM service_link WHERE service = 'musicbrainz'")
    op.drop_constraint("service_link_service_check", "service_link", type_="check")
    op.create_check_constraint("service_link_service_check", "service_link", WITHOUT)
