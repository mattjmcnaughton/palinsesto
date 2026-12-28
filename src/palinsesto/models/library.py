"""The Workspace's Library: artists, albums and their service links."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from palinsesto.models.accounts import created_at, table

# Where an album plays, plus MusicBrainz, the open database whose IDs link an
# album to its genres (MusicBrainz), similar artists (ListenBrainz) and awards
# (Wikidata). A MusicBrainz album ref is a release group MBID.
SERVICES = ("spotify", "apple", "tidal", "bandcamp", "musicbrainz")
MATCHED_BY = ("import", "upc", "search", "manual")


def one_of(column, values):
    return CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})")


artists = table(
    "artist",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False, index=True),
    Column("name", String(300), nullable=False),
    # The owner's mark: favourite or blocked. Never set, the artist's latest
    # verdict from before stars stands (repositories/desk.load).
    Column("mark", String(20)),
    Column("marked_at", DateTime(timezone=True)),
    created_at(),
    CheckConstraint("mark IN ('favourite', 'blocked')", name="artist_mark_check"),
)
albums = table(
    "album",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False, index=True),
    Column("title", String(500), nullable=False),
    Column("released", Date, nullable=False),
    Column("label", String(300)),
    Column("tracks", Integer, nullable=False),
    Column("seconds", Integer, nullable=False),
    # A lowercase slug such as "jazz" or "reggae". The list grows as genres
    # are tagged, so there is no fixed set; "unsorted" means not yet tagged.
    Column("genre", String(80), nullable=False),
    Column("upc", String(20)),
    Column("image_url", String(500)),
    Column("note", Text, nullable=False, server_default=""),
    # Kicked out on kicked_on, back on kicked_until; no
    # kicked_until means for good. The album stays in the Library, so a sync
    # finds it by its link and never brings it in again.
    Column("kicked_on", Date),
    Column("kicked_until", Date),
    # The owner's ask that it come back, from History or the album page:
    # `soon` (Play again soon), `must` (Must include) or `week` (Keep all
    # week), asked on again_on. Closing a session clears `soon` and `must` for
    # its albums; `week` ends 7 days after again_on.
    Column("again", String(10)),
    Column("again_on", Date),
    created_at(),
    CheckConstraint("genre ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="album_genre_check"),
    CheckConstraint("again IN ('soon', 'must', 'week')", name="album_again_check"),
    CheckConstraint("seconds > 0 AND tracks > 0"),
    CheckConstraint(
        "kicked_until IS NULL OR kicked_until > kicked_on", name="album_kick_check"
    ),
)
album_artists = table(
    "album_artist",
    Column("album_id", ForeignKey("album.id", ondelete="CASCADE"), nullable=False),
    Column("artist_id", ForeignKey("artist.id"), nullable=False),
    Column("position", Integer, nullable=False),
    UniqueConstraint("album_id", "artist_id"),
)
# A service link is a child of a Library record. Sessions and verdicts point at
# Library records, never at a service's identifier.
service_links = table(
    "service_link",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("album_id", ForeignKey("album.id", ondelete="CASCADE")),
    Column("artist_id", ForeignKey("artist.id", ondelete="CASCADE")),
    Column("service", String(20), nullable=False),
    Column("ref", String(500), nullable=False),
    Column("matched_by", String(20), nullable=False),
    one_of("service", SERVICES),
    one_of("matched_by", MATCHED_BY),
    CheckConstraint("(album_id IS NULL) <> (artist_id IS NULL)"),
    UniqueConstraint("album_id", "service"),
    UniqueConstraint("artist_id", "service"),
)
Index(
    "one_record_per_service_ref",
    service_links.c.workspace_id,
    service_links.c.service,
    service_links.c.ref,
    unique=True,
)
