"""Schedules: new spin sessions, library syncs and genre tagging.

After Accanto's scheduled tick (TDD 11): the scheduler only *starts* job runs,
and the in-process runner advances them under its one concurrency bound. It
also queues the Monday Prep (services/prep.py). Each check claims a
due date with one conditional update on `schedule.last_run_on`, so a date runs
at most once, across overlapping checks and processes. A date missed while
the app was down is not made up.

- discover, library_sync and genre_tagging queue their existing job, as the owner's
  button does, with the Workspace owner as the run's user and no credential.
- the New session schedule (kind "daily_mix") has two times on its days. At
  `at` it queues GENERATE_KIND, one step: open that day's session
  (closing the one before it, if it has albums) and Generate it from Tune
  (domains/generate.py), keeping albums the owner already put on it. At
  `send_at`, if set, it queues SEND_KIND: Sequence the session (the
  Maestro on the owner's own key, one short request, or a plain draft
  without one; an order the owner finalized stands), finalize it and send it to
  Spotify, generating it first if it has no albums. Each time claims its own
  date (`last_run_on`, `last_sent_on`). A session the owner already
  finalized is kept from Generate, and one already sent from Send.
"""

import asyncio
import contextlib
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

import structlog
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from palinsesto.domains import order as ordering
from palinsesto.domains import schedules as cadence
from palinsesto.models.accounts import workspaces
from palinsesto.models.schedules import schedules
from palinsesto.models.spin_sessions import spin_sessions
from palinsesto.repositories import desk as desk_repo
from palinsesto.repositories import jobs
from palinsesto.repositories.jobs import JobRun
from palinsesto.services import desk as desk_service
from palinsesto.services import model_keys, profile
from palinsesto.services import sequence as sequencing
from palinsesto.services.access import RejectionError, owned_workspace
from palinsesto.services.discover import KIND as DISCOVER_KIND
from palinsesto.services.guided import fill as guided_fill
from palinsesto.services.jobs import Step, StepError
from palinsesto.services.maestro import browser_only
from palinsesto.services.prep import PREP_HOUR
from palinsesto.services.sources import TAG_KIND
from palinsesto.services.spotify import (
    SYNC_KIND,
    UnfinishedSendError,
    connection_of,
    needs_reconnect,
)

log = structlog.get_logger(__name__)

GENERATE_KIND = "scheduled_mix"
SEND_KIND = "scheduled_send"
# The scheduler sleeps until the next schedule time; after a failed read it
# tries again sooner, and no nap lasts longer than an hour.
RETRY_AFTER = 60
MAX_NAP = 3600
NEVER = datetime.max.replace(tzinfo=UTC)
MONDAY = cadence.mask([0])
# What a new schedule shows before the owner saves one: off. Discover's batch
# lands Thursday evening, ready for Friday.
DEFAULTS = {
    cadence.NEW_SESSION: (cadence.mask([0, 2, 4]), time(6)),
    "discover": (cadence.mask([3]), time(20)),
    "library_sync": (cadence.mask(range(7)), time(4)),
    "genre_tagging": (cadence.mask(range(7)), time(5)),
}
JOB_OF = {
    "library_sync": SYNC_KIND,
    "genre_tagging": TAG_KIND,
    cadence.NEW_SESSION: GENERATE_KIND,
    "discover": DISCOVER_KIND,
}
NEEDS_SPOTIFY = ("library_sync",)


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
        "send_time": row["send_at"].strftime("%H:%M")
        if row and row["send_at"]
        else None,
        "next_send": (
            (
                p := cadence.next_run(
                    weekdays, row["send_at"], row["saved_at"], now, zone
                )
            )
            and p.isoformat()
        )
        if row and enabled and row["send_at"]
        else None,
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
    """One per app: the scheduler loop, the Generate step and the settings reads."""

    def __init__(
        self, sessions, config, spotify, prep, sequence_model=lambda: None, guided=None
    ):
        # spotify, prep, sequence_model and guided: factories, read per use so
        # tests swap them.
        self.sessions, self.config = sessions, config
        self.spotify, self.prep = spotify, prep
        self.sequence_model = sequence_model
        self.guided = guided
        # Set when the owner saves a schedule, so the scheduler reads it again.
        self.changed = asyncio.Event()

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
            "send_at": time.fromisoformat(body.send_time)
            if body.send_time and kind == cadence.NEW_SESSION
            else None,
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
        self.changed.set()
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
            for send, at, last in (
                (False, row["at"], row["last_run_on"]),
                (True, row["send_at"], row["last_sent_on"]),
            ):
                if at is None:
                    continue
                day = cadence.due(
                    row["weekdays"], at, row["saved_at"], now, row["time_zone"]
                )
                if day is None or last == day:
                    continue
                async with self.sessions() as session, session.begin():
                    started += await self._start(session, row, day, send)
        return started

    async def _start(self, session, row, day: date, send: bool = False) -> int:
        claim = schedules.c.last_sent_on if send else schedules.c.last_run_on
        claimed = await session.scalar(
            update(schedules)
            .where(schedules.c.id == row["id"], or_(claim.is_(None), claim < day))
            .values(
                {
                    claim: day,
                    schedules.c.outcome: "queued",
                    schedules.c.error: None,
                    schedules.c.detail: {},
                    schedules.c.finished_at: None,
                }
            )
            .returning(schedules.c.id)
        )
        if claimed is None:
            return 0
        kind, workspace_id = row["kind"], row["workspace_id"]
        blocker = (
            await spotify_blocker(session, workspace_id)
            if kind in NEEDS_SPOTIFY or send
            else None
        )
        if blocker is None:
            _, created = await jobs.start(
                session,
                workspace_id,
                SEND_KIND if send else JOB_OF[kind],
                row["owner_id"],
                None,
                stale_after=self.config.job_stale_after,
            )
            outcome = "queued" if kind == cadence.NEW_SESSION else "started"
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

    async def next_due(self, now: datetime) -> datetime | None:
        """When the next schedule time or Monday's Prep falls due after `now`."""
        async with self.sessions() as session:
            rows = (
                await session.execute(
                    select(
                        schedules.c.weekdays,
                        schedules.c.at,
                        schedules.c.send_at,
                        schedules.c.saved_at,
                        workspaces.c.time_zone,
                    )
                    .join(workspaces, workspaces.c.id == schedules.c.workspace_id)
                    .where(schedules.c.enabled, schedules.c.weekdays > 0)
                )
            ).all()
            zones = (await session.scalars(select(workspaces.c.time_zone))).all()
        times = [
            cadence.next_run(row.weekdays, at, row.saved_at, now, row.time_zone)
            for row in rows
            for at in (row.at, row.send_at)
            if at is not None
        ]
        times += [
            cadence.next_run(MONDAY, time(PREP_HOUR), now, now, zone)
            for zone in set(zones)
        ]
        return min((t for t in times if t), default=None)

    async def run_forever(self, wake) -> None:
        """The lifespan's scheduler loop: due schedules and Monday's Prep.

        It checks Postgres at startup, when a schedule falls due, and after the
        owner saves one; between those it sleeps, so Neon can suspend.
        """
        due_at: datetime | None = None  # None: check now
        while True:
            self.changed.clear()
            now = datetime.now(UTC)
            if due_at is None or now >= due_at:
                for name, check in (
                    ("schedules", self.tick),
                    ("prep", self.prep().schedule),
                ):
                    try:
                        if await check(now):
                            wake()
                    except Exception as error:  # keep the loop alive; log the type
                        log.warning("schedule_check_failed", check=name,
                                    error=type(error).__name__)  # fmt: skip
                try:
                    due_at = await self.next_due(now) or NEVER
                except Exception as error:
                    log.warning("schedule_check_failed", check="next",
                                error=type(error).__name__)  # fmt: skip
                    due_at = now + timedelta(seconds=RETRY_AFTER)
            # Naps stay short of an hour, so a clock change or a suspended
            # host costs at most that; a nap that ends early reads nothing.
            nap = min((due_at - datetime.now(UTC)).total_seconds(), MAX_NAP)
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(max(nap, 0)):
                    await self.changed.wait()
            if self.changed.is_set():
                due_at = None

    # --- the scheduled session ----------------------------------------------------

    def generate_step(self):
        return self._step(self._create)

    def send_step(self):
        return self._step(self._send_session)

    def _step(self, work):
        async def step(run: JobRun) -> Step:
            try:
                return await work(run.workspace_id)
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
                    schedules.c.kind == cadence.NEW_SESSION,
                )
                .values(
                    outcome=outcome, error=error, detail=detail, finished_at=func.now()
                )
            )

    async def _lock(self, session, workspace_id: int):
        # The same lock every desk write takes, so a hand edit can't interleave.
        return (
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

    async def _day(self, session, workspace_id: int, claim) -> date | None:
        return await session.scalar(
            select(claim).where(
                schedules.c.workspace_id == workspace_id,
                schedules.c.kind == cadence.NEW_SESSION,
            )
        )

    async def _open(self, session, workspace, day: date, kept) -> bool | None:
        """Open `day`'s session. Returns None, changing nothing, when
        `kept(session row)` says the owner already moved past it; otherwise
        whether it has no albums yet."""
        await desk_service.ensure_open_session(session, workspace)
        on_desk = await desk_repo.open_session(session, workspace["id"])
        if on_desk["starts_on"] > day or (
            on_desk["starts_on"] == day and kept(on_desk)
        ):
            return None
        entries = await desk_service.entries_of(session, on_desk["id"])
        if on_desk["starts_on"] < day:
            if entries:
                await desk_service.close_and_start(session, workspace, day)
            else:
                ahead = await desk_service.take_upcoming(session, workspace["id"], day)
                await session.execute(
                    update(spin_sessions)
                    .where(spin_sessions.c.id == on_desk["id"])
                    .values(starts_on=day, **ahead)
                )
            entries = []
        return not entries

    async def _on_desk(self, workspace_id: int, day: date, kept, top_up=False) -> bool:
        """Open `day`'s session and Generate it if it has no albums, or
        `top_up` it when the owner already started it. The guided plan
        (services/guided.py) runs between opening and filling, outside the
        Workspace lock. Returns False, changing nothing, when `kept` says the
        owner already moved past it."""
        async with self.sessions() as session, session.begin():
            workspace = await self._lock(session, workspace_id)
            empty = await self._open(session, workspace, day, kept)
        if empty is None:
            return False
        if not (empty or top_up):
            return True
        plan = None
        if self.guided is not None:
            plan = await self.guided().plan(
                workspace_id, workspace["owner_id"], automated=True
            )
        async with self.sessions() as session, session.begin():
            workspace = await self._lock(session, workspace_id)
            # The owner may have moved on while the plan was drafted.
            empty = await self._open(session, workspace, day, kept)
            if empty is None:
                return False
            if empty or top_up:
                filled = await guided_fill(session, workspace, plan)
                if not filled["spin_sessions"][-1]["entries"]:
                    raise StepError("no_albums")
        return True

    async def _create(self, workspace_id: int) -> Step:
        """Generate the day's session: keep albums already on it, fill the rest."""
        async with self.sessions() as session, session.begin():
            day = await self._day(session, workspace_id, schedules.c.last_run_on)
            if day is None:
                return Step({}, True)
            on_desk = await desk_repo.open_session(session, workspace_id)
            fresh = not on_desk or on_desk["starts_on"] != day
        # Generate tops up a session the owner already started.
        ready = await self._on_desk(
            workspace_id,
            day,
            lambda s: s["finalized_at"] is not None or s["sent"] is not None,
            top_up=not fresh,
        )
        async with self.sessions() as session, session.begin():
            data = await desk_service.load(session, workspace_id)
        if not ready:
            await self._finish(workspace_id, "kept", None, day=day.isoformat())
            return Step({"kept": 1}, True)
        current = data["spin_sessions"][-1]
        seconds = sum(
            data["albums"][e["album_id"]]["seconds"] for e in current["entries"]
        )
        await self._finish(
            workspace_id,
            "generated",
            None,
            day=day.isoformat(),
            albums=len(current["entries"]),
            minutes=round(seconds / 60),
        )
        return Step({"albums": len(current["entries"])}, True)

    async def _send_session(self, workspace_id: int) -> Step:
        """Sequence, finalize and send the day's session, generating it first
        if the create time hasn't, unless the owner already sent it."""
        async with self.sessions() as session, session.begin():
            day = await self._day(session, workspace_id, schedules.c.last_sent_on)
            if day is None:
                return Step({}, True)
        ready = await self._on_desk(workspace_id, day, lambda s: s["sent"] is not None)
        async with self.sessions() as session, session.begin():
            workspace = await self._lock(session, workspace_id)
            data = await desk_service.load(session, workspace_id)
            key = await model_keys.key_for(session, workspace["owner_id"], self.config)
        if not ready:
            await self._finish(workspace_id, "kept", None, day=day.isoformat())
            return Step({"kept": 1}, True)
        desk = desk_service.domain(data, desk_service.rules_of(workspace["policy"]))
        current = data["spin_sessions"][-1]
        ids = [e["album_id"] for e in current["entries"]]
        note, opener, closer = "kept", None, None
        if not current["finalized"]:
            # A session the owner finalized keeps their order.
            order = [desk.albums[i] for i in ids]
            opener = ordering.pinned(order, current["opener"])
            closer = ordering.pinned(order, current["closer"])
            if opener and opener == closer:
                closer = None
            feature = {e["album_id"]: e["feature"] for e in current["entries"]}
            order = [a for unit in ordering.units(order, feature) for a in unit]
            steps, note = await sequencing.sequence(
                order, desk.artists, opener, closer, feature, key, self.config,
                self.sequence_model(), sequencing.wishes(data),
            )  # fmt: skip
            ids = [s.album_id for s in steps]
        spotify = self.spotify()
        # Albums found on MusicBrainz get their Spotify link first, if they can.
        await spotify.link_lineup_for(workspace_id)

        async def send(*args):
            return await spotify.send_for(workspace_id, *args)

        try:
            async with self.sessions() as session, session.begin():
                locked = await self._lock(session, workspace_id)
                if not current["finalized"]:
                    pins = {"opener": opener, "closer": closer}
                    slots = {k: v and UUID(v) for k, v in pins.items()}
                    await desk_service.set_order([UUID(i) for i in ids], slots)(
                        session, locked
                    )
                tracks = await desk_service.deliver(session, locked, send)
                # The database is awake: the public page follows the Send.
                sent = await desk_service.load(session, workspace_id)
            profile.publish(locked["uuid"], sent, desk_service.today_of(locked))
        except UnfinishedSendError as unfinished:
            async with self.sessions() as session:
                await desk_service.keep_playlist(session, workspace_id, unfinished)
        seconds = sum(desk.albums[i].seconds for i in ids)
        await self._finish(
            workspace_id,
            "sent",
            None,
            day=day.isoformat(),
            albums=len(ids),
            tracks=tracks,
            minutes=round(seconds / 60),
            sequenced_by=(
                "owner" if note == "kept" else "rules" if note else "producer"
            ),
        )
        return Step({"albums": len(ids), "tracks": tracks}, True)
