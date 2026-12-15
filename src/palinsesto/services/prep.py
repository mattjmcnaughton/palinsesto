"""Monday's Prep: the Producer prepares the week overnight.

A background job (kind PREP_KIND) on the in-process runner, in four phases,
each advanced one bounded step at a time:

1. artists: link Library artists to MusicBrainz, ARTIST_LINKS_PER_STEP a step,
   by exact name and a confident score. Links stay, so later weeks skip this.
2. scan: the new release scan. One MusicBrainz search for every album by
   ARTISTS_PER_SEARCH linked artists gives new releases in the new release
   window (albums not in the Library) and the first-release dates of Library
   albums, which anniversaries need because Spotify dates many albums by a
   reissue.
3. match: find up to MATCHES new releases on Spotify, so they can be Picks.
4. draft: Favourites coming off cooldown and anniversaries from the desk, then one
   model call (agents/prep.py, no tools, no web search) on the owner's own
   OpenRouter key that chooses 3 to 5 Picks with sourced reasons. They are
   ordinary pending propose_pick Proposals; the owner applies them.

The scheduler (services/schedules.py) queues a run for each Workspace whose
owner has a model key once it is Monday PREP_HOUR in the Workspace's time
zone, one per week. The owner can also prepare the week from the Producer
drawer. Findings live on the
prep_sheet row, never in the job cursor, which holds positions only.
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import and_, exists, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from palinsesto.domains import candidates as r
from palinsesto.integrations.musicbrainz import ARTISTS_PER_SEARCH
from palinsesto.integrations.pacing import SourceError
from palinsesto.integrations.spotify import SpotifyError
from palinsesto.models.accounts import workspaces
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.producer import model_keys, prep_sheets, proposals
from palinsesto.repositories import desk as desk_repo
from palinsesto.repositories import jobs
from palinsesto.repositories.jobs import JobRun
from palinsesto.services import desk as desk_service
from palinsesto.services import model_keys as model_key_service
from palinsesto.services.access import RejectionError, owned_workspace
from palinsesto.services.jobs import Step, StepError
from palinsesto.services.openrouter import (
    STUB_MODEL_ID,
    ProducerUnavailableError,
    model_id,
    resolve_model,
)
from palinsesto.services.producer import browser_only
from palinsesto.services.sources import MIN_SCORE, _link, plain_title, same_title
from palinsesto.services.tools import MAX_OPEN, PickInput

log = structlog.get_logger(__name__)

PREP_KIND = "prep_sheet"
PREP_HOUR = 3
ARTIST_LINKS_PER_STEP = 20
PAGES_PER_BATCH = 4
MATCHES = 8
BUSY_STEPS = 6
# The model call: one request, plus one retry if its answer doesn't validate.
REQUEST_LIMIT = 3
OPTIONS_PER_LANE = 4
PHASES = ("artists", "scan", "match", "draft")
LANE_NAMES = {
    "new_release": "New releases",
    "first_play": "First plays",
    "kept_artist": "Kept artists",
}


def monday_of_now(time_zone: str, now: datetime) -> date:
    return desk_repo.monday_of(desk_repo.today_in(time_zone, now))


def anniversary(first_release: str, monday: date) -> tuple[date, int] | None:
    """The day this week a full first-release date turns a year older, and how
    many years, or None."""
    if len(first_release) != 10:
        return None
    released = date.fromisoformat(first_release)
    for offset in range(7):
        day = monday + timedelta(days=offset)
        if (day.month, day.day) == (released.month, released.day):
            years = day.year - released.year
            return (day, years) if years > 0 else None
    return None


class Prep:
    """One per app: the prep job's handler, its scheduler and its reads."""

    def __init__(self, sessions, config, sources, spotify, *, model_resolver=None):
        # sources and spotify: factories, read per step so tests can swap them.
        self.sessions, self.config = sessions, config
        self.sources, self.spotify = sources, spotify
        self.resolve_model = model_resolver or resolve_model
        self._agent = None

    @property
    def agent(self):
        # Built on first use: pydantic-ai costs startup time on the Box.
        if self._agent is None:
            from palinsesto.agents.prep import build_prep

            self._agent = build_prep()
        return self._agent

    # --- starting runs ------------------------------------------------------------

    async def _queue(self, session, workspace, user_id: int, now: datetime, *, reset):
        """Queue a run and its Prep for this week; returns (run uuid, created)."""
        monday = monday_of_now(workspace["time_zone"], now)
        run, created = await jobs.start(
            session,
            workspace["id"],
            PREP_KIND,
            user_id,
            stale_after=self.config.job_stale_after,
        )
        if created:
            fresh = {
                "state": "preparing",
                "content": {},
                "model": None,
                "cost_usd": None,
                "error": None,
                "ready_at": None,
            }
            query = pg_insert(prep_sheets).values(
                workspace_id=workspace["id"], starts_on=monday
            )
            query = (
                query.on_conflict_do_update(
                    index_elements=["workspace_id", "starts_on"], set_=fresh
                )
                if reset
                else query.on_conflict_do_nothing()
            )
            await session.execute(query)
        return run, created

    async def start(self, actor, workspace_uuid: UUID) -> None:
        """Prepare this week now, from the drawer; replaces this week's Prep."""
        browser_only(actor)
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            await self._queue(
                session, workspace, actor.user_id, datetime.now(UTC), reset=True
            )

    async def schedule(self, now: datetime) -> int:
        """Queue Monday's prep for every Workspace due one. Returns how many."""
        queued = 0
        async with self.sessions() as session, session.begin():
            due = (
                (
                    await session.execute(
                        select(workspaces).where(
                            exists().where(
                                model_keys.c.user_id == workspaces.c.owner_id
                            )
                        )
                    )
                )
                .mappings()
                .all()
            )
            for workspace in due:
                local = now.astimezone(desk_repo.ZoneInfo(workspace["time_zone"]))
                if local.weekday() != 0 or local.hour < PREP_HOUR:
                    continue
                monday = local.date()
                have = await session.scalar(
                    select(prep_sheets.c.id).where(
                        prep_sheets.c.workspace_id == workspace["id"],
                        prep_sheets.c.starts_on == monday,
                    )
                )
                if have:
                    continue
                _, created = await self._queue(
                    session, workspace, workspace["owner_id"], now, reset=False
                )
                queued += created
        return queued

    # --- the job ------------------------------------------------------------------

    def step_handler(self):
        async def step(run: JobRun) -> Step:
            cursor = run.cursor or {"phase": "artists", "after": 0, "busy": 0}
            sheet = await self._preparing(run.workspace_id)
            if sheet is None:
                return Step({}, True, cursor)
            try:
                phase = getattr(self, "_" + cursor["phase"])
                return await phase(run, sheet, cursor)
            except StepError as error:
                await self._settle(sheet, state="failed", error=error.code)
                raise

        return step

    async def _preparing(self, workspace_id: int):
        async with self.sessions() as session:
            return (
                (
                    await session.execute(
                        select(prep_sheets)
                        .where(
                            prep_sheets.c.workspace_id == workspace_id,
                            prep_sheets.c.state == "preparing",
                        )
                        .order_by(prep_sheets.c.starts_on.desc())
                        .limit(1)
                    )
                )
                .mappings()
                .first()
            )

    async def _settle(self, sheet, **values) -> None:
        async with self.sessions() as session, session.begin():
            await session.execute(
                update(prep_sheets)
                .where(prep_sheets.c.id == sheet["id"])
                .values(**values)
            )

    async def _busy(self, cursor: dict) -> Step:
        streak = cursor.get("busy", 0) + 1
        if streak >= BUSY_STEPS:
            raise StepError("musicbrainz_busy")
        await asyncio.sleep(self.sources().busy_pause)
        return Step({}, False, {**cursor, "busy": streak})

    @staticmethod
    def _next(phase: str) -> dict:
        return {"phase": PHASES[PHASES.index(phase) + 1], "after": 0, "busy": 0}

    async def _artists(self, run: JobRun, sheet, cursor: dict) -> Step:
        linked = exists().where(
            service_links.c.artist_id == artists.c.id,
            service_links.c.service == "musicbrainz",
        )
        async with self.sessions() as session:
            batch = (
                await session.execute(
                    select(artists.c.id, artists.c.name)
                    .where(
                        artists.c.workspace_id == run.workspace_id,
                        artists.c.id > cursor["after"],
                        ~linked,
                    )
                    .order_by(artists.c.id)
                    .limit(ARTIST_LINKS_PER_STEP)
                )
            ).all()
        if not batch:
            return Step({}, False, self._next("artists"))
        musicbrainz = self.sources().musicbrainz
        found: list[tuple[int, str]] = []
        after = cursor["after"]
        for artist_id, name in batch:
            try:
                hits = await musicbrainz.find_artists(name, 3)
            except SourceError as error:
                if error.code == "busy":
                    break
                if error.code != "not_found":
                    raise StepError(f"{error.service}_{error.code}") from None
                hits = []
            best = [
                a
                for a in hits
                if a.score >= MIN_SCORE and a.name.casefold() == name.casefold()
            ]
            if best:
                found.append((artist_id, best[0].mbid))
            after = artist_id
        if found:
            async with self.sessions() as session, session.begin():
                for artist_id, mbid in found:
                    await session.execute(
                        _link(run.workspace_id, "artist_id", artist_id, mbid)
                    )
        if after == cursor["after"]:
            return await self._busy(cursor)
        return Step(
            {"artists_linked": len(found)},
            False,
            {"phase": "artists", "after": after, "busy": 0},
        )

    async def _scan(self, run: JobRun, sheet, cursor: dict) -> Step:
        async with self.sessions() as session:
            batch = (
                await session.execute(
                    select(artists.c.id, artists.c.name, service_links.c.ref)
                    .join(service_links, service_links.c.artist_id == artists.c.id)
                    .where(
                        artists.c.workspace_id == run.workspace_id,
                        service_links.c.service == "musicbrainz",
                        artists.c.id > cursor["after"],
                    )
                    .order_by(artists.c.id)
                    .limit(ARTISTS_PER_SEARCH)
                )
            ).all()
            if not batch:
                return Step({}, False, self._next("scan"))
            held = (
                await session.execute(
                    select(album_artists.c.artist_id, albums.c.uuid, albums.c.title)
                    .join(albums, albums.c.id == album_artists.c.album_id)
                    .where(album_artists.c.artist_id.in_([a.id for a in batch]))
                )
            ).all()
            workspace = (
                await session.execute(
                    select(workspaces.c.time_zone, workspaces.c.policy).where(
                        workspaces.c.id == run.workspace_id
                    )
                )
            ).one()
        groups = []
        musicbrainz = self.sources().musicbrainz
        offset = 0
        try:
            for _ in range(PAGES_PER_BATCH):
                page, total = await musicbrainz.albums_by_artists(
                    [a.ref for a in batch], offset
                )
                groups += page
                offset += len(page)
                if not page or offset >= total:
                    break
        except SourceError as error:
            if error.code == "busy":
                return await self._busy(cursor)
            raise StepError(f"{error.service}_{error.code}") from None

        artist_of = {a.ref: a.id for a in batch}
        library: dict[int, list[tuple[UUID, str]]] = {}
        for artist_id, album_uuid, title in held:
            library.setdefault(artist_id, []).append((album_uuid, title))
        monday = sheet["starts_on"]
        window = desk_service.rules_of(workspace.policy).new_release_window_days
        since = (monday - timedelta(days=window)).isoformat()
        until = (monday + timedelta(days=6)).isoformat()
        dates: dict[str, str] = {}
        new_releases: list[dict] = []
        for group in groups:
            if group.secondary_types or not group.first_release:
                continue
            ours = [artist_of[m] for m, _ in group.artists if m in artist_of]
            match = next(
                (
                    u
                    for a in ours
                    for u, title in library.get(a, [])
                    if same_title(title, group.title)
                ),
                None,
            )
            if match:
                dates[str(match)] = group.first_release
            elif (
                len(group.first_release) == 10 and since <= group.first_release <= until
            ):
                new_releases.append(
                    {
                        "mbid": group.mbid,
                        "title": group.title,
                        "artists": [name for _, name in group.artists],
                        "first_release": group.first_release,
                    }
                )
        async with self.sessions() as session, session.begin():
            content = await session.scalar(
                select(prep_sheets.c.content)
                .where(prep_sheets.c.id == sheet["id"])
                .with_for_update()
            )
            # `currents` and `gold` are the keys prep_sheet.content was first
            # written with; sheet_view gives them their names.
            seen = {c["mbid"] for c in content.get("currents", [])}
            content["currents"] = content.get("currents", []) + [
                c for c in new_releases if c["mbid"] not in seen
            ]
            content["first_release"] = {**content.get("first_release", {}), **dates}
            content["scanned_artists"] = content.get("scanned_artists", 0) + len(batch)
            await session.execute(
                update(prep_sheets)
                .where(prep_sheets.c.id == sheet["id"])
                .values(content=content)
            )
        return Step(
            {"artists_scanned": len(batch), "currents": len(new_releases)},
            False,
            {"phase": "scan", "after": batch[-1].id, "busy": 0},
        )

    async def _match(self, run: JobRun, sheet, cursor: dict) -> Step:
        content = dict(sheet["content"])
        new_releases = sorted(
            content.get("currents", []), key=lambda c: c["first_release"], reverse=True
        )
        try:
            api = await self.spotify().workspace_api(run.workspace_id, background=True)
        except RejectionError:
            api = None
        if api:
            for release in new_releases[:MATCHES]:
                query = f"{release['artists'][0] if release['artists'] else ''} "
                query += plain_title(release["title"])
                try:
                    found = await api.search_albums(query.strip())
                except SpotifyError:
                    break
                names = {n.casefold() for n in release["artists"]}
                hit = next(
                    (
                        a
                        for a in found
                        if same_title(a.title, release["title"])
                        and names & {n.casefold() for _, n in a.artists}
                    ),
                    None,
                )
                if hit:
                    release["spotify_ref"] = hit.ref
                    release["image_url"] = hit.image_url
        # A release already in the Library is the engine's New releases lane.
        async with self.sessions() as session, session.begin():
            kept = []
            for release in new_releases:
                ref = release.get("spotify_ref")
                if ref and await desk_repo.linked(
                    session, run.workspace_id, "spotify", ref
                ):
                    continue
                kept.append(release)
            content["currents"] = kept
            await session.execute(
                update(prep_sheets)
                .where(prep_sheets.c.id == sheet["id"])
                .values(content=content)
            )
        return Step({}, False, self._next("match"))

    async def _draft(self, run: JobRun, sheet, cursor: dict) -> Step:
        from pydantic_ai import UsageLimits

        from palinsesto.agents.prep import BLOCK_TAG, render_prep

        content = dict(sheet["content"])
        async with self.sessions() as session, session.begin():
            workspace = (
                (
                    await session.execute(
                        select(workspaces)
                        .where(workspaces.c.id == run.workspace_id)
                        .with_for_update()
                    )
                )
                .mappings()
                .one()
            )
            data = await desk_service.load(session, run.workspace_id)
            tune = await desk_repo.tune(session, run.workspace_id)
            key = await model_key_service.key_for(
                session, workspace["owner_id"], self.config
            )
            pending = await session.execute(
                select(proposals.c.input).where(
                    proposals.c.workspace_id == run.workspace_id,
                    proposals.c.state == "pending",
                    proposals.c.tool == "propose_pick",
                )
            )
            taken = {str(i.get("album_id") or i.get("spotify_ref")) for (i,) in pending}
        rules = desk_service.rules_of(workspace["policy"])
        view = desk_service.view(data, rules)
        desk = desk_service.domain(data, rules)
        current = desk.current
        taken |= {p["album_id"] for p in data["picks"]}
        history = r.history(desk)
        not_for_me = {
            a for a, m in history.artist_verdict.items() if m.verdict == "not_for_me"
        }
        not_for_me_names = {data["artists"][a]["name"].casefold() for a in not_for_me}

        favourites: list[dict[str, Any]] = []
        for c in view["candidates"]:
            if c["lane"] != "favourite":
                continue
            off = r.weeks_between(history.album_last[c["album_id"]].session, current)
            favourites.append(
                {
                    "album_id": c["album_id"],
                    "reason": c["reason"],
                    "back_this_week": off == rules.favourite_cooldown_weeks,
                }
            )
        favourites.sort(key=lambda f: not f["back_this_week"])
        anniversaries: list[dict[str, Any]] = []
        for album_id, first in content.get("first_release", {}).items():
            hit = anniversary(first, sheet["starts_on"])
            album = data["albums"].get(album_id)
            if hit and album and not album["kicked"]:
                anniversaries.append(
                    {
                        "album_id": album_id,
                        "first_release": first,
                        "day": hit[0].isoformat(),
                        "years": hit[1],
                    }
                )
        anniversaries.sort(key=lambda a: a["day"])
        new_releases = [
            c
            for c in content.get("currents", [])
            if not not_for_me_names & {n.casefold() for n in c["artists"]}
        ]

        def clean(text: str) -> str:
            return BLOCK_TAG.sub("[redacted]", " ".join(text.split()))[:200]

        def library_option(album_id: str, source: str) -> dict:
            a = data["albums"][album_id]
            names = [data["artists"][x]["name"] for x in a["artist_ids"]]
            return {
                "album_id": album_id,
                "title": a["title"],
                "artists": names,
                "year": int(a["released"][:4]),
                "genre": a["genre"],
                "image_url": a["image_url"],
                "source": source,
            }

        options: list[dict] = []
        for c in [c for c in new_releases if c.get("spotify_ref")][:OPTIONS_PER_LANE]:
            options.append(
                {
                    "spotify_ref": c["spotify_ref"],
                    "title": c["title"],
                    "artists": c["artists"],
                    "year": int(c["first_release"][:4]),
                    "genre": None,
                    "image_url": c.get("image_url"),
                    "source": f"New release on MusicBrainz, out {c['first_release']}; "
                    "not in the Library yet.",
                }
            )
        for f in favourites[:OPTIONS_PER_LANE]:
            options.append(library_option(f["album_id"], "Favourite: " + f["reason"]))
        for a in anniversaries[:OPTIONS_PER_LANE]:
            options.append(
                library_option(
                    a["album_id"],
                    f"Anniversary: first released {a['first_release']} "
                    f"(MusicBrainz), {a['years']} years on {a['day']}.",
                )
            )
        for lane in ("new_release", "first_play", "kept_artist"):
            for c in [c for c in view["candidates"] if c["lane"] == lane][
                :OPTIONS_PER_LANE
            ]:
                name = LANE_NAMES[lane]
                options.append(library_option(c["album_id"], f"{name}: {c['reason']}"))
        unique: dict[str, dict] = {}
        for o in options:
            ref = o.get("album_id") or o["spotify_ref"]
            if ref not in taken and ref not in unique:
                unique[ref] = o
        options = list(unique.values())

        facts = [
            f"{len(new_releases)} new releases by Library artists in the window.",
            f"{len(favourites)} Favourites are past the cooldown, "
            f"{sum(f['back_this_week'] for f in favourites)} of them back this week.",
            f"{len(anniversaries)} Library albums have an anniversary this week.",
        ]
        prompt = render_prep(
            r.week_number(sheet["starts_on"]),
            current_brief(data),
            tune.get("guidance", ""),
            [
                clean(f"{', '.join(o['artists'])}, {o['title']} ({o['year']}). ")
                + clean(o["source"])
                for o in options
            ],
            facts,
        )
        note, picks, error = "", [], None
        model_name = cost = None
        try:
            chosen = model_id(self.config)
            if key is None and chosen != STUB_MODEL_ID:
                raise ProducerUnavailableError("model_key_required")
            if options:
                model = self.resolve_model(self.config, key, web=False)
                async with asyncio.timeout(self.config.producer_reply_timeout):
                    result = await self.agent.run(
                        prompt,
                        model=model,
                        usage_limits=UsageLimits(request_limit=REQUEST_LIMIT),
                    )
                model_name = chosen
                usage = result.usage
                cost = getattr(usage, "cost", None)
                note = result.output.note.strip()
                seen: set[int] = set()
                for p in result.output.picks:
                    if 1 <= p.option <= len(options) and p.option not in seen:
                        seen.add(p.option)
                        picks.append((options[p.option - 1], p.reason.strip()))
                log.info(
                    "prep_draft",
                    outcome="success",
                    requests=usage.requests,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                )
        except ProducerUnavailableError as problem:
            error = (
                "model_key_required"
                if str(problem) == "model_key_required"
                else "producer_unavailable"
            )
        except TimeoutError:
            error = "timeout"
        except Exception as problem:
            log.warning("prep_draft", outcome="failure", error=type(problem).__name__)
            error = "upstream_error"

        drafted = await self._propose(run.workspace_id, picks)
        content.update(
            {
                "currents": new_releases,
                "gold": favourites,
                "anniversaries": anniversaries,
                "picks": drafted,
                "note": note,
                "options": len(options),
            }
        )
        await self._settle(
            sheet,
            state="ready",
            content=content,
            model=model_name,
            cost_usd=cost,
            error=error,
            ready_at=func.now(),
        )
        return Step({"picks": len(drafted)}, True, cursor)

    async def _propose(self, workspace_id: int, picks) -> list[dict]:
        """Store each chosen Pick as a pending propose_pick Proposal."""
        drafted = []
        async with self.sessions() as session, session.begin():
            await session.execute(
                select(workspaces.c.id)
                .where(workspaces.c.id == workspace_id)
                .with_for_update()
            )
            open_now = await session.scalar(
                select(func.count())
                .select_from(proposals)
                .where(
                    proposals.c.workspace_id == workspace_id,
                    proposals.c.state == "pending",
                )
            )
            for option, reason in picks[: max(0, MAX_OPEN - open_now)]:
                if len(reason) < 3:
                    continue
                args = PickInput(
                    album_id=option.get("album_id"),
                    spotify_ref=option.get("spotify_ref"),
                    reason=reason[:300],
                )
                display = {
                    k: option[k]
                    for k in ("title", "artists", "year", "genre", "image_url")
                }
                display.update(
                    {k: option[k] for k in ("album_id", "spotify_ref") if k in option}
                )
                found = await session.scalar(
                    insert(proposals)
                    .values(
                        workspace_id=workspace_id,
                        interface="producer",
                        tool="propose_pick",
                        input=args.model_dump(mode="json"),
                        display={**display, "reason": args.reason},
                    )
                    .returning(proposals.c.uuid)
                )
                drafted.append(
                    {
                        "proposal_id": str(found),
                        "title": option["title"],
                        "artists": option["artists"],
                        "reason": args.reason,
                    }
                )
        return drafted

    # --- reads --------------------------------------------------------------------

    async def read(self, session, actor, workspace_uuid: UUID) -> dict:
        """The latest Prep and its run, for the Producer drawer."""
        browser_only(actor)
        async with session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
            sheet = (
                (
                    await session.execute(
                        select(prep_sheets)
                        .where(prep_sheets.c.workspace_id == workspace["id"])
                        .order_by(prep_sheets.c.starts_on.desc())
                        .limit(1)
                    )
                )
                .mappings()
                .first()
            )
            run = await jobs.latest(
                session,
                workspace["id"],
                PREP_KIND,
                stale_after=self.config.job_stale_after,
            )
            ids = [
                UUID(p["proposal_id"])
                for p in (sheet["content"].get("picks", []) if sheet else [])
            ]
            states = dict(
                (
                    await session.execute(
                        select(proposals.c.uuid, proposals.c.state).where(
                            and_(
                                proposals.c.workspace_id == workspace["id"],
                                proposals.c.uuid.in_(ids),
                            )
                        )
                    )
                ).all()
            )
        return {
            "sheet": sheet_view(sheet, run, states),
            "run": desk_service.public_sync(run),
            "prep_hour": PREP_HOUR,
        }


def current_brief(data: dict) -> str:
    return data["spin_sessions"][-1]["brief"]


def sheet_view(sheet, run, states: dict) -> dict | None:
    if sheet is None:
        return None
    content = sheet["content"]
    state, error = sheet["state"], sheet["error"]
    if state == "preparing" and run and run["state"] in ("failed", "cancelled"):
        state, error = "failed", run["error_code"] or run["state"]
    return {
        "id": str(sheet["uuid"]),
        "starts_on": sheet["starts_on"].isoformat(),
        "week": r.week_number(sheet["starts_on"]),
        "state": state,
        "error": error,
        "note": content.get("note", ""),
        "picks": [
            {**p, "state": states.get(UUID(p["proposal_id"]), "dismissed")}
            for p in content.get("picks", [])
        ],
        # Stored under the keys the column was first written with.
        "new_releases": content.get("currents", []),
        "favourites": content.get("gold", []),
        "anniversaries": content.get("anniversaries", []),
        "scanned_artists": content.get("scanned_artists", 0),
        "model": sheet["model"],
        "cost_usd": float(sheet["cost_usd"]) if sheet["cost_usd"] is not None else None,
        "ready_at": sheet["ready_at"] and sheet["ready_at"].isoformat(),
    }
