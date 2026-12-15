"""Schedules: the owner's days and time for automatic sessions, syncs and tagging.

One row per Workspace and kind (domains/schedules.KINDS); a missing row is
off. `last_run_on` is the local date the scheduler last claimed: claiming is
one conditional update, so an overlapping check or a second process never runs
a date twice. Outcomes are codes and counts only, never album titles.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from palinsesto.domains.schedules import KINDS
from palinsesto.models.accounts import table
from palinsesto.models.library import one_of

schedules = table(
    "schedule",
    Column("workspace_id", ForeignKey("workspace.id"), nullable=False),
    Column("kind", String(40), nullable=False),
    Column("enabled", Boolean, nullable=False, server_default="false"),
    # Monday is bit 0, Sunday bit 6.
    Column("weekdays", Integer, nullable=False, server_default="0"),
    # Local to the Workspace's time zone.
    Column("at", Time, nullable=False),
    # When the owner last saved it: a time already past that day waits a day.
    Column(
        "saved_at", DateTime(timezone=True), server_default=func.now(), nullable=False
    ),
    Column("last_run_on", Date),
    # The New session schedule's send time, if any, and the date it last ran.
    Column("send_at", Time),
    Column("last_sent_on", Date),
    # queued, sent, kept or skipped; error is a safe code.
    Column("outcome", String(20)),
    Column("error", String(80)),
    Column("detail", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("finished_at", DateTime(timezone=True)),
    one_of("kind", KINDS),
    CheckConstraint("weekdays BETWEEN 0 AND 127", name="schedule_weekdays_check"),
    UniqueConstraint("workspace_id", "kind"),
)
