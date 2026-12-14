"""Job runs: leased background work for the in-process runner (services/jobs.py).

Copied from Accanto, which ported it from aleph. A job run is operational state:
its steps change musical records only through the same writes the desk uses.
"""

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from palinsesto.models.accounts import created_at, table

ACTIVE = ("queued", "running")

runs = table(
    "job_run",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("kind", String(80), nullable=False),
    # The User who started the run; null for a scheduled run.
    Column("user_id", ForeignKey("app_user.id")),
    # The session or API key that started it, for steps that must re-check it.
    Column("credential_kind", String(20)),
    Column("credential_uuid", Uuid),
    Column("state", String(20), nullable=False, server_default="queued"),
    # Lease: set by the database clock when a step is claimed.
    Column("claimed_at", DateTime(timezone=True)),
    # Fencing token: a step settles only while its claim is still the latest.
    Column("claims", Integer, nullable=False, server_default="0"),
    Column("steps", Integer, nullable=False, server_default="0"),
    # Counts only, summed over steps, such as {"imported": 25}.
    Column("counts", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    # Where the next step resumes, such as a page offset. Never personal text.
    Column("cursor", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("error_code", String(80)),
    # Not claimable before this, such as while Spotify asks Palinsesto to wait.
    Column("not_before", DateTime(timezone=True)),
    created_at(),
    Column(
        "updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False
    ),
    Column("finished_at", DateTime(timezone=True)),
    CheckConstraint(
        "state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
        name="job_run_state_check",
    ),
    CheckConstraint(
        "(state = 'running') = (claimed_at IS NOT NULL)", name="job_run_lease_check"
    ),
    Index(
        "job_run_active",
        "workspace_id",
        "kind",
        unique=True,
        postgresql_where=text("state IN ('queued', 'running')"),
    ),
)
