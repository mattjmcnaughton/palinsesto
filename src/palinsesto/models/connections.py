"""A Workspace's encrypted service connection and its Connect authorizations."""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from palinsesto.models.accounts import created_at, table
from palinsesto.models.library import one_of

CONNECTION_STATES = ("credentials", "connected", "error")

# One row per Workspace and service. Bring-your-own-app: the owner's own Spotify
# client ID is stored in the clear (Spotify shows it in URLs anyway); the client
# secret and refresh token are encrypted together with Fernet in `secret`.
connections = table(
    "service_connection",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("service", String(20), nullable=False),
    Column("client_id", String(64), nullable=False),
    Column("secret", Text, nullable=False),
    Column("state", String(20), nullable=False),
    # A safe error code (see integrations/spotify.py), never provider text.
    Column("error", String(40)),
    Column("account_name", String(200)),
    Column("connected_at", DateTime(timezone=True)),
    # The scopes Spotify granted at Connect; null for grants made before 0003.
    Column("scopes", String(500)),
    Column("synced_at", DateTime(timezone=True)),
    # Library sync reads saved albums added after this; null means read them all.
    Column("saved_through", DateTime(timezone=True)),
    # Spotify's last Retry-After: no Web API call goes out before it.
    Column("blocked_until", DateTime(timezone=True)),
    # Web API requests per hour, for the daily budget (domains/spotify_budget).
    Column("spent", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    created_at(),
    one_of("service", ("spotify",)),
    one_of("state", CONNECTION_STATES),
    UniqueConstraint("workspace_id", "service"),
)
# A single-use, browser-bound "Connect Spotify" authorization.
authorizations = table(
    "service_authorization",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("state_digest", String(64), nullable=False, unique=True),
    Column("binding_digest", String(64), nullable=False),
    Column("verifier", String, nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)
# One of the owner's own Spotify playlists as library sync last read it. A
# playlist whose snapshot_id has not changed is not read again. `albums` maps a
# Spotify album ID to at most 2 of its distinct track IDs on this playlist,
# which is all the 2-track rule needs across playlists.
playlists = table(
    "spotify_playlist",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("playlist_id", String(64), nullable=False),
    Column("snapshot_id", String(200), nullable=False),
    Column("albums", JSONB, nullable=False),
    # {album ID: [title, lead artist, track count]} from the playlist's pages.
    Column("details", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    UniqueConstraint("workspace_id", "playlist_id"),
)
# Each album a library sync imported, for the list in Settings.
sync_imports = table(
    "spotify_sync_import",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("job_run_id", ForeignKey("job_run.id", ondelete="CASCADE"), nullable=False),
    Column("album_id", ForeignKey("album.id", ondelete="CASCADE"), nullable=False),
    # "saved" or "playlist": why sync imported it.
    Column("source", String(20), nullable=False),
    created_at(),
)
Index("spotify_sync_import_run", sync_imports.c.job_run_id, sync_imports.c.id)
