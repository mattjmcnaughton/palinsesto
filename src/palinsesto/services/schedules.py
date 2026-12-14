"""Schedules: automatic daily mixes, library syncs and genre tagging.

After Accanto's scheduled tick (TDD 11): the scheduler only *starts* job runs,
and the in-process runner advances them under its one concurrency bound. It
also queues the Monday prep sheet (services/prep.py). Each check claims a
due date with one conditional update on `schedule.last_run_on`, so a date runs
at most once, across overlapping checks and processes. A date missed while
the app was down is not made up.

- library_sync and genre_tagging queue their existing job, as the owner's
  button does, with the Workspace owner as the run's user and no credential.
- daily_mix queues MIX_KIND, one step: Auto-fill the day's mix from the
  Library (domains/auto_mix.py, the browser's sliders), keep any albums the
  owner already put on it, Sequence it (the Producer on the owner's own key,
  one short request, or the rules without one), then send it to Spotify. A
  day the owner already sent is kept as it is.
"""

import asyncio
from datetime import UTC, date, datetime, time
from uuid import UUID

import structlog
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from palinsesto.domains import flow
from palinsesto.domains import schedules as cadence
from palinsesto.domains.auto_mix import auto_fill
from palinsesto.models.accounts import workspaces
from palinsesto.models.schedules import schedules
from palinsesto.repositories import desk as desk_repo
from palinsesto.repositories import jobs
from palinsesto.repositories.jobs import JobRun
from palinsesto.services import desk as desk_service
from palinsesto.services import model_keys
from palinsesto.services import sequence as sequencing
from palinsesto.services.access import RejectionError, owned_workspace
from palinsesto.services.jobs import Step, StepError
from palinsesto.services.producer import browser_only
from palinsesto.services.sources import TAG_KIND
from palinsesto.services.spotify import SYNC_KIND, connection_of, needs_reconnect

log = structlog.get_logger(__name__)

MIX_KIND = "scheduled_mix"
CHECK_EVERY = 60
# What a new schedule shows before the owner saves one: off.
DEFAULTS = {
    "daily_mix": (cadence.mask([0, 2, 4]), time(6)),
    "library_sync": (cadence.mask(range(7)), time(4)),
    "genre_tagging": (cadence.mask(range(7)), time(5)),
}
JOB_OF = {"library_sync": SYNC_KIND, "genre_tagging": TAG_KIND, "daily_mix": MIX_KIND}
NEEDS_SPOTIFY = ("library_sync", "daily_mix")


def view(kind: str, row, now: datetime, zone: str) -> dict:
    weekdays, at = (row["weekdays"], row["at"]) if row else DEFAULTS[kind]
    enabled = bool(row and row["enabled"])
    upcoming = (
        cadence.next_run(weekdays, at, row["saved_at"], now, zone)
        if row and enabled
        else None
    )
    last = (
        {
            "on": row["last_run_on"].isoformat(),
            "outcome": row["outcome"],
            "error": row["error"],
            "detail": row["detail"],
        }
        if row and row["last_run_on"]
        else None
    )
    return {
        "kind": kind,
        "enabled": enabled,
        "days": cadence.days_of(weekdays),
        "time": at.strftime("%H:%M"),
        "next_run": upcoming and upcoming.isoformat(),
        "last": last,
    }


async def spotify_blocker(session, workspace_id: int) -> str | None:
    """Why Spotify work can't start now, as a safe code, or None."""
    row = await connection_of(session, workspace_id)
    if row is None:
        return "spotify_not_set_up"
    if row["state"] != "connected":
        return f"spotify_{row['error'] or 'not_connected'}"
    if needs_reconnect(row):
        return "spotify_reconnect_required"
    return None


class Schedules:
    """One per app: the scheduler loop, the mix step and the settings reads."""

    def __init__(self, sessions, config, spotify, prep, sequence_model=lambda: None):
        # spotify, prep and sequence_model: factories, read per use so tests swap them.
        self.sessions, self.config = sessions, config
        self.spotify, self.prep = spotify, prep
        self.sequence_model = sequence_model

    # --- settings -----------------------------------------------------------------

    async def read(self, session, actor, workspace_uuid: UUID) -> dict:
        browser_only(actor)
        async with session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
            rows = (
                (
                    await session.execute(
                        select(schedules).where(
                            schedules.c.workspace_id == workspace["id"]
                        )
                    )
                )
                .mappings()
                .all()
            )
        stored = {r["kind"]: r for r in rows}
        now = datetime.now(UTC)
        zone = workspace["time_zone"]
        return {
            "time_zone": zone,
            "schedules": [view(k, stored.get(k), now, zone) for k in cadence.KINDS],
        }

    async def save(self, session, actor, workspace_uuid: UUID, kind: str, body):
        browser_only(actor)
        if body.enabled and not body.days:
            raise RejectionError("invalid_schedule", "Pick at least one day.", 422)
        values = {
            "enabled": body.enabled,
            "weekdays": cadence.mask(body.days),
            "at": time.fromisoformat(body.time),
            "saved_at": func.now(),
        }
        async with session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            await session.execute(
                pg_insert(schedules)
                .values(workspace_id=workspace["id"], kind=kind, **values)
                .on_conflict_do_update(
                    index_elements=["workspace_id", "kind"], set_=values
                )
            )
        return await self.read(session, actor, workspace_uuid)

    # --- the scheduler ------------------------------------------------------------

    async def tick(self, now: datetime) -> int:
        """Start every schedule due at `now`, each date once. Returns how many."""
        async with self.sessions() as session:
            enabled = (
                (
                    await session.execute(
                        select(schedules, workspaces.c.time_zone, workspaces.c.owner_id)
                        .join(workspaces, workspaces.c.id == schedules.c.workspace_id)
                        .where(schedules.c.enabled, schedules.c.weekdays > 0)
                    )
                )
                .mappings()
                .all()
            )
        started = 0
        for row in enabled:
            day = cadence.due(
                row["weekdays"], row["at"], row["saved_at"], now, row["time_zone"]
            )
            if day is None or row["last_run_on"] == day:
                continue
            async with self.sessions() as session, session.begin():
                started += await self._start(session, row, day)
        return started

    async def _start(self, session, row, day: date) -> int:
        claimed = await session.scalar(
            update(schedules)
            .where(
                schedules.c.id == row["id"],
                or_(schedules.c.last_run_on.is_(None), schedules.c.last_run_on < day),
            )
            .values(
                last_run_on=day,
                outcome="queued",
                error=None,
                detail={},
                finished_at=None,
            )
            .returning(schedules.c.id)
        )
        if claimed is None:
            return 0
        kind, workspace_id = row["kind"], row["workspace_id"]
        blocker = (
            await spotify_blocker(session, workspace_id)
            if kind in NEEDS_SPOTIFY
            else None
        )
        if blocker is None:
            _, created = await jobs.start(
                session,
                workspace_id,
                JOB_OF[kind],
                row["owner_id"],
                None,
                stale_after=self.config.job_stale_after,
            )
            outcome = "queued" if kind == "daily_mix" else "started"
            detail = {} if created else {"already_running": True}
        else:
            outcome, detail = "skipped", {}
        await session.execute(
            update(schedules)
            .where(schedules.c.id == row["id"])
            .values(
                outcome=outcome,
                error=blocker,
                detail=detail,
                finished_at=None if outcome == "queued" else func.now(),
            )
        )
        log.info("schedule_started", kind=kind, outcome=outcome, code=blocker)
        return int(blocker is None)

    async def every_minute(self, wake) -> None:
        """The lifespan's scheduler loop: due schedules and Monday's prep sheet."""
        while True:
            now = datetime.now(UTC)
            for name, check in (
                ("schedules", self.tick),
                ("prep", self.prep().schedule),
            ):
                try:
                    if await check(now):
                        wake()
                except Exception as error:  # keep the loop alive; log only the type
                    log.warning("schedule_check_failed", check=name,
                                error=type(error).__name__)  # fmt: skip
            await asyncio.sleep(CHECK_EVERY)

    # --- the automatic mix --------------------------------------------------------

    def mix_step(self):
        async def step(run: JobRun) -> Step:
            try:
                return await self._mix(run.workspace_id)
            except (StepError, RejectionError) as error:
                await self._finish(run.workspace_id, "failed", error.code)
                if isinstance(error, StepError):
                    raise
                raise StepError(error.code) from None
            except Exception:
                await self._finish(run.workspace_id, "failed", "step_failed")
                raise

        return step

    async def _finish(self, workspace_id: int, outcome: str, error=None, **detail):
        async with self.sessions() as session, session.begin():
            await session.execute(
                update(schedules)
                .where(
                    schedules.c.workspace_id == workspace_id,
                    schedules.c.kind == "daily_mix",
                )
                .values(
                    outcome=outcome, error=error, detail=detail, finished_at=func.now()
                )
            )

    async def _mix(self, workspace_id: int) -> Step:
        async with self.sessions() as session, session.begin():
            day = await session.scalar(
                select(schedules.c.last_run_on).where(
                    schedules.c.workspace_id == workspace_id,
                    schedules.c.kind == "daily_mix",
                )
            )
            workspace = (
                (
                    await session.execute(
                        select(workspaces).where(workspaces.c.id == workspace_id)
                    )
                )
                .mappings()
                .one()
            )
            data = await desk_service.load(session, workspace_id)
            settings = await desk_repo.mix_settings(session, workspace_id)
            key = await model_keys.key_for(session, workspace["owner_id"], self.config)
        if day is None:
            return Step({}, True)
        existing = data["daily"].get(day.isoformat()) or {}
        if existing.get("sent"):
            # The owner already sent this day by hand: leave it alone.
            await self._finish(workspace_id, "kept", None, day=day.isoformat())
            return Step({"kept": 1}, True)
        ids = auto_fill(data, day, settings)
        if not ids:
            raise StepError("no_albums")
        desk = desk_service.domain(data, desk_service.policy_of(workspace["policy"]))
        order = [desk.albums[i] for i in ids]
        opener = flow.pinned(order, existing.get("opener"))
        closer = flow.pinned(order, existing.get("closer"))
        if opener and opener == closer:
            closer = None
        steps, note = await sequencing.sequence(
            order, desk.artists, opener, closer, {}, key, self.config,
            self.sequence_model(),
        )  # fmt: skip
        ordered = [UUID(s.album_id) for s in steps]
        spotify = self.spotify()

        async def send(*args):
            return await spotify.send_for(workspace_id, *args)

        async with self.sessions() as session, session.begin():
            # The same lock every desk write takes, so a hand edit can't interleave.
            locked = (
                (
                    await session.execute(
                        select(workspaces)
                        .where(workspaces.c.id == workspace_id)
                        .with_for_update()
                    )
                )
                .mappings()
                .one()
            )
            await desk_service.save_daily(day, ordered)(session, locked)
            tracks = await desk_service.deliver_daily(session, locked, day, send)
        seconds = sum(desk.albums[str(i)].seconds for i in ordered)
        await self._finish(
            workspace_id,
            "sent",
            None,
            day=day.isoformat(),
            albums=len(ordered),
            tracks=tracks,
            minutes=round(seconds / 60),
            sequenced_by="rules" if note else "producer",
        )
        return Step({"albums": len(ordered), "tracks": tracks}, True)
