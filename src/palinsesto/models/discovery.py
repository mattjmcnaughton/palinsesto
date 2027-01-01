"""Discover: new albums shown to the owner one at a time (migration 0021).

Each row is one MusicBrainz release group the Discover job found, with what the
card shows and the facts Interested needs to put it in the Library without
another lookup. Waiting until the owner decides; Interested links the Library
album it became, Passed keeps its artist out of later batches. Each card is in
one section (migration 0038): Your artists, a new album by an artist already in
the Library, or New artists. An album MusicBrainz does not link to Spotify is
kept waiting but never shown (SHOWN), so later batches skip it without asking
MusicBrainz again.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    and_,
)
from sqlalchemy.dialects.postgresql import JSONB

from palinsesto.models.accounts import created_at, table
from palinsesto.models.library import one_of

DISCOVERY_STATES = ("waiting", "interested", "passed")
# How it was found: a web search on the owner's key, or ListenBrainz neighbours.
DISCOVERY_VIA = ("web", "similar")
# Your artists: new albums by artists in the Library; New artists: the rest.
YOUR_ARTISTS, NEW_ARTISTS = "your_artists", "new_artists"
SECTIONS = (YOUR_ARTISTS, NEW_ARTISTS)

discoveries = table(
    "discovery",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False, index=True),
    Column("mbid", String(36), nullable=False),
    Column("title", String(500), nullable=False),
    # [[artist MBID, name], ...] in credit order.
    Column("artists", JSONB, nullable=False),
    # YYYY, YYYY-MM or YYYY-MM-DD, as MusicBrainz gives it.
    Column("first_release", String(10), nullable=False),
    Column("genre", String(80), nullable=False),
    Column("tracks", Integer, nullable=False),
    Column("seconds", Integer, nullable=False),
    Column("image_url", String(500)),
    # The Spotify album MusicBrainz links it to, for the card's player.
    Column("spotify_ref", String(100)),
    Column("reason", Text, nullable=False),
    Column("source", String(200), nullable=False),
    Column("source_url", String(500)),
    Column("via", String(20), nullable=False),
    Column("section", String(20), nullable=False, server_default=NEW_ARTISTS),
    # The artist whose ListenBrainz neighbours led to it, if any.
    Column("seed", String(300)),
    Column("state", String(20), nullable=False, server_default="waiting"),
    Column("album_id", ForeignKey("album.id", ondelete="SET NULL")),
    # Whether Interested made a new Library album, which Undo may remove.
    Column("created_album", Boolean, nullable=False, server_default="false"),
    created_at(),
    Column("decided_at", DateTime(timezone=True)),
    one_of("state", DISCOVERY_STATES),
    one_of("via", DISCOVERY_VIA),
    CheckConstraint(
        "section IN ('your_artists', 'new_artists')", name="discovery_section_check"
    ),
    UniqueConstraint("workspace_id", "mbid"),
)

# What the owner sees waiting on Discover, and what the header counts: only
# albums whose card can play Spotify's player.
SHOWN = and_(discoveries.c.state == "waiting", discoveries.c.spotify_ref.is_not(None))
