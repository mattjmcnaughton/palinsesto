"""The Producer: Picks, proposals, memories, conversations and credentials.

Memories and conversations belong to a User; Picks and proposals to a
Workspace, like every musical record. The owner's written guidance is the
Workspace's `mix_settings` (daily mixes, migration 0002).
"""

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from palinsesto.models.accounts import created_at, table
from palinsesto.models.catalog import one_of

# Who drafted a proposal or memory: the built-in Producer, or an outside agent.
INTERFACES = ("producer", "mcp", "api")
# Proposals can also come from the Trails job (services/trails.py, 0009).
PROPOSAL_INTERFACES = (*INTERFACES, "trails")
PROPOSAL_STATES = ("pending", "applied", "dismissed")
MEMORY_STATES = ("proposed", "kept", "dismissed")
LIMIT_RESETS = ("daily", "weekly", "monthly")

picks = table(
    "pick",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False, index=True),
    Column("album_id", ForeignKey("album.id"), nullable=False),
    # The sourced sentence the owner approved; shown as the candidate's reason.
    Column("reason", Text, nullable=False),
    # Up next: goes on the next lineup Auto-fill or Generate builds (0022).
    Column("up_next", Boolean, nullable=False, server_default="false"),
    created_at(),
    UniqueConstraint("workspace_id", "album_id"),
)
proposals = table(
    "proposal",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False, index=True),
    Column("interface", String(20), nullable=False),
    # The catalog tool and its validated input; applying validates it again.
    Column("tool", String(60), nullable=False),
    Column("input", JSONB, nullable=False),
    # What the card shows, read from the catalog or Spotify when drafted.
    Column("display", JSONB, nullable=False),
    Column("state", String(20), nullable=False, server_default="pending"),
    Column("error", String(60)),
    created_at(),
    Column("resolved_at", DateTime(timezone=True)),
    one_of("interface", PROPOSAL_INTERFACES),
    one_of("state", PROPOSAL_STATES),
)
memories = table(
    "memory",
    Column("user_id", ForeignKey("app_user.id"), nullable=False, index=True),
    Column("text", Text, nullable=False),
    Column("interface", String(20), nullable=False),
    Column("state", String(20), nullable=False, server_default="proposed"),
    created_at(),
    Column("resolved_at", DateTime(timezone=True)),
    one_of("interface", INTERFACES),
    one_of("state", MEMORY_STATES),
)
conversations = table(
    "producer_conversation",
    Column("user_id", ForeignKey("app_user.id"), nullable=False, index=True),
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    created_at(),
    Column("last_turn_at", DateTime(timezone=True), nullable=False),
)
messages = table(
    "producer_message",
    Column(
        "conversation_id",
        ForeignKey("producer_conversation.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("position", Integer, nullable=False),
    Column("role", String(20), nullable=False),
    Column("content", Text, nullable=False),
    # Proposal and memory UUIDs this reply drafted, so cards show after reload.
    Column("drafted", JSONB, nullable=False, server_default="[]"),
    created_at(),
    one_of("role", ("owner", "producer")),
    UniqueConstraint("conversation_id", "position"),
)
api_keys = table(
    "api_key",
    Column("user_id", ForeignKey("app_user.id"), nullable=False, index=True),
    Column("name", String(80), nullable=False),
    Column("digest", String(64), nullable=False, unique=True),
    Column("hint", String(4), nullable=False),
    created_at(),
    Column("last_used_at", DateTime(timezone=True)),
    Column("revoked_at", DateTime(timezone=True)),
)
# One OpenRouter key per User, provisioned by the operator with a spend limit
# (python -m palinsesto.model_keys). Fernet ciphertext under
# CONNECTION_SECRET_KEY; never returned or logged.
model_keys = table(
    "model_key",
    Column("user_id", ForeignKey("app_user.id"), nullable=False, unique=True),
    Column("ciphertext", Text, nullable=False),
    Column("hint", String(4), nullable=False),
    Column("openrouter_hash", String(200), nullable=False),
    Column("limit_usd", Numeric(10, 2)),
    Column("limit_reset", String(20)),
    created_at(),
    one_of("limit_reset", LIMIT_RESETS),
)

# The Monday prep sheet the Producer writes overnight, one per Workspace and week.
# content: {currents, gold, anniversaries, picks, note}; built up while preparing.
prep_sheets = table(
    "prep_sheet",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("starts_on", Date, nullable=False),
    Column("state", String(20), nullable=False, server_default="preparing"),
    Column("content", JSONB, nullable=False, server_default="{}"),
    Column("model", String(120)),
    # What the model call cost on the owner's OpenRouter key, in US dollars.
    Column("cost_usd", Numeric(10, 6)),
    Column("error", String(60)),
    created_at(),
    Column("ready_at", DateTime(timezone=True)),
    one_of("state", ("preparing", "ready", "failed")),
    UniqueConstraint("workspace_id", "starts_on"),
)
