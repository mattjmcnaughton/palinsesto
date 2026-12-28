"""Spin sessions, open and in the history, with their entries and stars.

They replace weeks and daily mixes, which migration 0024 dropped.
"""

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from palinsesto.domains.candidates import LANES
from palinsesto.models.accounts import created_at, table
from palinsesto.models.library import one_of

# The verdicts given before stars (migration 0031); stored, never written now.
VERDICTS = ("favourite", "keep", "neutral", "not_for_me")

spin_sessions = table(
    "spin_session",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    # The day it plays, local to the Workspace.
    Column("starts_on", Date, nullable=False),
    # Empty for a session; "Week 50" for one copied from a week.
    Column("name", String(40), nullable=False, server_default=""),
    Column("closed_at", DateTime(timezone=True)),
    # Finalized: the lineup is locked until the owner reopens it.
    Column("finalized_at", DateTime(timezone=True)),
    # The last send: {at, service, playlist_ref, album_ids, tracks}.
    Column("sent", JSONB),
    # The Spotify playlist Sends fill. Kept even when a Send fails after
    # creating it, so the next Send fills it instead of creating another.
    Column("playlist_ref", Text),
    # Album UUIDs skipped for this session only.
    Column("skipped", ARRAY(Uuid), nullable=False, server_default="{}"),
    Column("brief", Text, nullable=False, server_default=""),
    # From before row pins: a pinned opener and closer (album UUIDs), read as
    # pinned entries and cleared by the next lineup write; see repositories/desk.
    Column("opener_album_id", Uuid),
    Column("closer_album_id", Uuid),
    # The day's own Tune sliders (DAY_TUNE), set ahead on its upcoming
    # session or on the open one; None reads the Workspace's Tune.
    Column("tune", JSONB(none_as_null=True)),
    created_at(),
)
Index("spin_session_workspace", spin_sessions.c.workspace_id, spin_sessions.c.starts_on)
# The Tune a day can set for itself; guidance and limits stay the Workspace's.
DAY_TUNE = ("discovery", "era", "variety", "album_length", "track_length", "hours")
# A day after the open session's, with the brief and Tune the owner wrote for
# it ahead. The session that opens on that day takes them, and the row goes.
upcoming_sessions = table(
    "upcoming_session",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("starts_on", Date, nullable=False),
    Column("brief", Text, nullable=False, server_default=""),
    Column("tune", JSONB(none_as_null=True)),
    created_at(),
    UniqueConstraint("workspace_id", "starts_on"),
)
# Exactly one session is open at a time.
Index(
    "one_open_session",
    spin_sessions.c.workspace_id,
    unique=True,
    postgresql_where=spin_sessions.c.closed_at.is_(None),
)
spin_entries = table(
    "spin_entry",
    Column(
        "session_id", ForeignKey("spin_session.id", ondelete="CASCADE"), nullable=False
    ),
    Column("album_id", ForeignKey("album.id"), nullable=False),
    Column("position", Integer, nullable=False),
    Column("lane", String(20), nullable=False),
    Column("reason", Text, nullable=False),
    # Retired: read as stars and artist marks (repositories/desk.load), never written.
    Column("verdict", String(20)),
    # 1 to 5, or missed: the owner didn't get to it, so it doesn't count as played.
    Column("stars", SmallInteger),
    Column("missed", Boolean, nullable=False, server_default="false"),
    Column("note", Text, nullable=False, server_default=""),
    # A Feature's title: adjacent entries with the same one play as a block.
    Column("feature", String(80)),
    # Pinned: Generate and Sequence keep the album in the lineup and in its
    # place. A session's opener_album_id and closer_album_id, from before row
    # pins, read as pinned too.
    Column("pinned", Boolean, nullable=False, server_default="false"),
    one_of("lane", LANES),
    one_of("verdict", VERDICTS),
    CheckConstraint(
        "stars BETWEEN 1 AND 5 AND NOT missed OR stars IS NULL",
        name="spin_entry_stars_check",
    ),
    UniqueConstraint("session_id", "album_id"),
)
# Refine: the owner's conversation with the Maestro about a session's lineup,
# kept so it survives a reload or another device. A Maestro turn is written
# pending and filled in by a job run (services/refine.py), so a reply still
# coming finishes without the browser.
refine_turns = table(
    "refine_turn",
    Column(
        "session_id", ForeignKey("spin_session.id", ondelete="CASCADE"), nullable=False
    ),
    Column("position", Integer, nullable=False),
    Column("role", String(10), nullable=False),
    Column("text", Text, nullable=False, server_default=""),
    # pending, done or failed; only Maestro turns are ever pending.
    Column("state", String(10), nullable=False, server_default="done"),
    Column("error", String(40)),
    # Maestro turns: {base: {album_ids, pinned}} while pending, then also
    # album_ids, pinned, changes, seconds and cost_usd. Album UUIDs. Drafts from
    # before row pins have opener and closer instead of pinned.
    Column("draft", JSONB),
    created_at(),
    one_of("role", ("owner", "producer")),
    one_of("state", ("pending", "done", "failed")),
    UniqueConstraint("session_id", "position"),
)
