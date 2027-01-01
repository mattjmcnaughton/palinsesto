"""Discover: new albums, shown one at a time, that the owner marks or passes.

Each card is in one section: Your artists, a new album by an artist already in
the Library, or New artists. A background job (KIND) fills each section to
SECTION_TARGET waiting albums in five phases, each one bounded step at a time:

1. link: Interested albums without a Spotify link get one Spotify search each,
   so they can be sent. Any Spotify failure skips this phase; nothing else in
   Discover calls Spotify.
2. web: one model request on the owner's OpenRouter key, searching with the
   model's own provider search where it has one (Google for Gemini), aimed at
   the genres the owner plays (agents/discover.py), returns up to eight leads
   with the page each came from. Its cost is counted on the run, in millionths
   of a dollar. When the owner asked for something (their Discover guidance),
   the answer also names the period to look in and the artists to start
   ListenBrainz from.
3. fresh: ListenBrainz Fresh Releases, the albums of the last 90 days, each
   with its MusicBrainz release group, so none needs a search. Your artists:
   up to FRESH_LEADS by Library artists, starred and favourite artists first.
   New artists: up to FRESH_LEADS, picked at random, by ListenBrainz
   neighbours of FRESH_SEEDS artists picked at random from those the owner
   starred (four or five stars) or marked favourite, one per seed. Skipped
   when the ask names a period.
4. similar: ListenBrainz artists heard alongside up to SEEDS artists: those
   the ask named, else favourite artists, ones with an album at four or five
   stars, or ones marked Interested; never one in the Library.
5. match: one lead a step. MusicBrainz confirms the album, its first-release
   date (within NEW_DAYS, or the period asked for), genres, track count and
   length, so Interested needs no lookup and an invented album never reaches
   a card. Each lead is checked with a few small reads: an album already
   shown or in the Library is dropped before MusicBrainz is asked about it.
   Only an album MusicBrainz links to Spotify shows, so every card plays
   Spotify's player; others are kept unseen so no later batch asks about them
   again. When the leads run out short of the targets, the batch goes back to
   similar for new neighbours, up to ROUNDS passes in all.

Variety: the queue holds at most one waiting card per credited artist and one
per seed (the starred artist whose neighbours led to it), whatever the source.

Interested makes the album a Library album (linked to MusicBrainz, and to
the Spotify album its card plays, with no Spotify request) and a Pick marked
Up next, with the card's reason. Passed keeps its artist out of later batches,
and the web search is told what the owner passed on. Both can be undone.
"""

import asyncio
import random
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import delete, exists, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB, distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert

from palinsesto.domains import candidates as r
from palinsesto.domains.genres import genre_from
from palinsesto.integrations.pacing import SourceError
from palinsesto.integrations.spotify import SpotifyError
from palinsesto.models.accounts import workspaces
from palinsesto.models.discovery import (
    NEW_ARTISTS,
    SECTIONS,
    SHOWN,
    YOUR_ARTISTS,
    discoveries,
)
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.maestro import picks
from palinsesto.models.spin_sessions import spin_entries, spin_sessions
from palinsesto.repositories import desk as desk_repo
from palinsesto.repositories import jobs
from palinsesto.repositories.jobs import JobRun
from palinsesto.services import desk
from palinsesto.services import model_keys as model_key_service
from palinsesto.services.access import RejectionError, owned_workspace
from palinsesto.services.jobs import Step, StepError
from palinsesto.services.maestro import browser_only
from palinsesto.services.openrouter import (
    DISCOVER_TOOLS,
    STUB_MODEL_ID,
    MaestroUnavailableError,
    model_id,
    resolve_model,
)
from palinsesto.services.sources import plain_title, same_title, title_key

log = structlog.get_logger(__name__)

KIND = "discover"
# A batch stops once this many albums wait in each section.
SECTION_TARGET = 6
# "New": first released within about eighteen months.
NEW_DAYS = 548
SEEDS = 6
# Neighbours per artist the ask named; the owner's own seeds give one each.
NEIGHBOURS = 3
LINKS_PER_RUN = 8
BUSY_STEPS = 6
REQUEST_LIMIT = 3
GUIDANCE_CHARS = 300
PHASES = ("link", "web", "fresh", "similar", "match")
FRESH_SEEDS = 6
FRESH_LEADS = 8
# Genres the web search is pointed at: the Library's most common ones.
TOP_GENRES = 6
# Various Artists: its compilations are nobody's new album.
VARIOUS_ARTISTS = "89ad4ac3-39f7-470e-963a-56509c546377"
# Passes through similar and match a batch makes to fill the queue.
ROUNDS = 3
COVER = "https://coverartarchive.org/release-group/{}/front-250"
# Albums with this many stars or more say what the owner likes.
LIKED_STARS = 4


def full_date(first_release: str) -> str:
    """A MusicBrainz date (YYYY, YYYY-MM or YYYY-MM-DD) as its first day."""
    return (first_release + "-01-01")[:10]


def window(cursor: dict) -> tuple[str, str]:
    """First-release dates a batch accepts: the period asked for, else new."""
    if cursor.get("era"):
        return cursor["era"]
    return (date.today() - timedelta(days=NEW_DAYS)).isoformat(), "9999-12-31"


def full(waiting: dict[str, int]) -> bool:
    """Whether every section has its target waiting."""
    return all(waiting.get(x, 0) >= SECTION_TARGET for x in SECTIONS)


def turns(*lists: list) -> list:
    """The lists' items taking turns, so none crowds out the others."""
    longest = max((len(x) for x in lists), default=0)
    return [x[i] for i in range(longest) for x in lists if i < len(x)]


def card(row) -> dict:
    return {
        "id": str(row["uuid"]),
        "title": row["title"],
        "artists": [name for _, name in row["artists"]],
        "year": int(row["first_release"][:4]),
        "first_release": row["first_release"],
        "genre": row["genre"],
        "minutes": round(row["seconds"] / 60),
        "image_url": row["image_url"],
        "spotify_ref": row["spotify_ref"],
        "reason": row["reason"],
        "source": row["source"],
        "source_url": row["source_url"],
        "state": row["state"],
        "section": row["section"],
    }


async def _taste(session, workspace_id: int) -> dict[str, Any]:
    """What the owner liked and passed on, and what is already known."""
    data = await desk.load(session, workspace_id)
    domain = desk.domain(data, r.Rules())
    history = r.history(domain)
    liked = sorted(
        (
            (
                play.session.starts_on,
                album_id,
                play.stars,
                r.day_label(play.session.starts_on),
            )
            for album_id, play in history.album_last.items()
            if (play.stars or 0) >= LIKED_STARS and album_id in data["albums"]
        ),
        reverse=True,
    )
    rows = (
        (
            await session.execute(
                select(discoveries)
                .where(discoveries.c.workspace_id == workspace_id)
                .order_by(discoveries.c.decided_at.desc().nulls_last())
            )
        )
        .mappings()
        .all()
    )
    library_artists = {a["name"].casefold() for a in data["artists"].values()}
    # MusicBrainz artist ID -> a Library artist's name.
    library_mbids = {
        link["ref"]: a["name"]
        for a in data["artists"].values()
        for link in a.get("links") or []
        if link["service"] == "musicbrainz"
    }
    shown = [x for x in rows if x["state"] == "waiting" and x["spotify_ref"]]
    blocked = {
        domain.artists[a].casefold()
        for a in domain.marked("blocked")
        if a in domain.artists
    }

    def names(album_id: str) -> list[str]:
        a = data["albums"][album_id]
        return [data["artists"][x]["name"] for x in a["artist_ids"]]

    passed = [x for x in rows if x["state"] == "passed"]
    interested = [x for x in rows if x["state"] == "interested"]
    passed_genres: dict[str, int] = {}
    for x in passed:
        passed_genres[x["genre"]] = passed_genres.get(x["genre"], 0) + 1
    liked_genres = {x["genre"] for x in interested} | {
        data["albums"][a]["genre"] for _, a, _, _ in liked
    }
    # The genres the owner plays: starred ones first, then the Library's most
    # common.
    held: dict[str, int] = {}
    for a in data["albums"].values():
        held[a["genre"]] = held.get(a["genre"], 0) + 1
    genres = [data["albums"][a]["genre"] for _, a, _, _ in liked] + sorted(
        held, key=lambda g: -held[g]
    )
    return {
        "data": data,
        "genres": list(dict.fromkeys(g for g in genres if g != "unsorted"))[
            :TOP_GENRES
        ],
        "liked": [
            (
                ", ".join(names(a)),
                data["albums"][a]["title"],
                data["albums"][a]["genre"],
            )
            for _, a, _, _ in liked[:15]
        ]
        + [(x["artists"][0][1], x["title"], x["genre"]) for x in interested[:10]],
        # (artist name, why) for the ListenBrainz seeds, newest first.
        "seeds": [
            (names(a)[0], f"whose album you gave {v} stars on {n}")
            for _, a, v, n in liked
            if names(a)
        ]
        + [
            (data["artists"][a]["name"], "a favourite artist of yours")
            for a in domain.marked("favourite")
        ],
        "interested_seeds": [
            (x["artists"][0][1], "whom you marked Interested")
            for x in interested
            if x["artists"]
        ],
        "passed": [(x["artists"][0][1], x["title"], x["genre"]) for x in passed[:15]],
        # Passed on Discover, or blocked: never suggested again.
        "passed_artists": {n.casefold() for x in passed for _, n in x["artists"]}
        | blocked,
        # A genre passed three times and never liked is left alone.
        "avoid_genres": sorted(
            g
            for g, count in passed_genres.items()
            if count >= 3 and g not in liked_genres and g != "unsorted"
        ),
        "known_artists": {n.casefold() for x in rows for _, n in x["artists"]},
        "library_artists": library_artists,
        "library_mbids": library_mbids,
        "waiting": {x: sum(1 for y in shown if y["section"] == x) for x in SECTIONS},
        "waiting_artists": {n.casefold() for x in shown for _, n in x["artists"]},
        "waiting_seeds": {x["seed"].casefold() for x in shown if x["seed"]},
    }


class Discover:
    """One per app: the Discover job's handler, its reads and the owner's marks."""

    def __init__(self, sessions, config, sources, spotify, *, model_resolver=None):
        # sources and spotify: factories, read per step so tests can swap them.
        self.sessions, self.config = sessions, config
        self.sources, self.spotify = sources, spotify
        self.resolve_model = model_resolver or resolve_model
        self._agent = None

    @property
    def agent(self):
        if self._agent is None:
            from palinsesto.agents.discover import build_discover

            self._agent = build_discover()
        return self._agent

    # --- the owner ----------------------------------------------------------------

    async def start(self, actor, workspace_uuid: UUID) -> tuple[UUID, bool]:
        browser_only(actor)
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            return await jobs.start(
                session,
                workspace["id"],
                KIND,
                actor.user_id,
                (actor.credential_kind, actor.credential_uuid),
                stale_after=self.config.job_stale_after,
            )

    async def cancel(self, actor, workspace_uuid: UUID) -> None:
        browser_only(actor)
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            latest = await jobs.latest(
                session, workspace["id"], KIND, stale_after=self.config.job_stale_after
            )
            if latest:
                await jobs.cancel(session, workspace["id"], latest["uuid"])

    async def read(self, actor, workspace_uuid: UUID) -> dict:
        """The waiting albums, oldest first, the latest run and the guidance."""
        browser_only(actor)
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
            waiting = (
                (
                    await session.execute(
                        select(discoveries)
                        .where(
                            discoveries.c.workspace_id == workspace["id"],
                            SHOWN,
                        )
                        .order_by(discoveries.c.id)
                    )
                )
                .mappings()
                .all()
            )
            run = await jobs.latest(
                session, workspace["id"], KIND, stale_after=self.config.job_stale_after
            )
        return {
            "waiting": [card(x) for x in waiting],
            "run": desk.public_sync(run),
            "guidance": workspace["discover_guidance"],
        }

    async def guide(self, actor, workspace_uuid: UUID, guidance: str) -> dict:
        """Save what the owner asks Discover for; later batches follow it."""
        browser_only(actor)
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
            await session.execute(
                update(workspaces)
                .where(workspaces.c.id == workspace["id"])
                .values(discover_guidance=" ".join(guidance.split()))
            )
        return await self.read(actor, workspace_uuid)

    async def leave_up_next(self, actor, workspace_uuid: UUID, album_uuid: UUID):
        """Take an album off Up next; it stays a Pick, and loses Must include
        or Keep all week. Answers with the desk."""

        async def change(session, workspace):
            album = await desk_repo.album_id(session, workspace["id"], album_uuid)
            if album is None:
                raise desk.not_found("album")
            await session.execute(
                update(picks)
                .where(
                    picks.c.workspace_id == workspace["id"], picks.c.album_id == album
                )
                .values(up_next=False)
            )
            await session.execute(
                update(albums)
                .where(albums.c.id == album, albums.c.again.in_(("must", "week")))
                .values(again=None, again_on=None)
            )

        browser_only(actor)
        async with self.sessions() as session:
            return await desk.write(session, actor, workspace_uuid, change)

    async def _row(self, session, workspace_id: int, discovery_uuid: UUID):
        row = (
            (
                await session.execute(
                    select(discoveries)
                    .where(
                        discoveries.c.workspace_id == workspace_id,
                        discoveries.c.uuid == discovery_uuid,
                    )
                    .with_for_update()
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise desk.not_found("discovery")
        return row

    async def decide(self, actor, workspace_uuid, discovery_uuid, decision: str):
        """Interested returns the new desk; Passed returns the card."""
        browser_only(actor)
        if decision == "passed":
            async with self.sessions() as session, session.begin():
                workspace = await owned_workspace(session, actor, workspace_uuid)
                row = await self._row(session, workspace["id"], discovery_uuid)
                if row["state"] != "waiting":
                    raise settled()
                return card(await _settle(session, row["id"], state="passed"))

        async def change(session, workspace):
            row = await self._row(session, workspace["id"], discovery_uuid)
            if row["state"] != "waiting":
                raise settled()
            album, created = await _album_for(session, workspace["id"], row)
            # The card's own Spotify link, from MusicBrainz: no Spotify request.
            ref = row["spotify_ref"]
            if created and ref:
                await session.execute(
                    pg_insert(service_links)
                    .values(
                        workspace_id=workspace["id"],
                        album_id=album,
                        service="spotify",
                        ref=ref,
                        matched_by="search",
                    )
                    .on_conflict_do_nothing()
                )
            await session.execute(
                pg_insert(picks)
                .values(
                    workspace_id=workspace["id"],
                    album_id=album,
                    reason=row["reason"],
                    up_next=True,
                )
                .on_conflict_do_update(
                    index_elements=[picks.c.workspace_id, picks.c.album_id],
                    set_={"up_next": True},
                )
            )
            await _settle(
                session,
                row["id"],
                state="interested",
                album_id=album,
                created_album=created,
            )

        async with self.sessions() as session:
            return await desk.write(session, actor, workspace_uuid, change)

    async def undo(self, actor, workspace_uuid, discovery_uuid):
        """Put a decided album back in the queue. Undoing Interested removes its
        Pick, and the album too when Discover made it and it never played."""
        browser_only(actor)

        async def change(session, workspace):
            row = await self._row(session, workspace["id"], discovery_uuid)
            if row["state"] == "waiting":
                raise RejectionError("discovery_waiting", "Nothing to undo.", 409)
            album = row["album_id"]
            if row["state"] == "interested" and album is not None:
                await session.execute(
                    delete(picks).where(
                        picks.c.workspace_id == workspace["id"],
                        picks.c.album_id == album,
                    )
                )
                if row["created_album"] and not await _used(session, album):
                    await session.execute(delete(albums).where(albums.c.id == album))
            await _settle(
                session,
                row["id"],
                state="waiting",
                album_id=None,
                created_album=False,
                decided_at=None,
            )

        async with self.sessions() as session:
            return await desk.write(session, actor, workspace_uuid, change)

    # --- the job ------------------------------------------------------------------

    def step_handler(self):
        async def step(run: JobRun) -> Step:
            cursor = run.cursor or {"phase": "link", "leads": [], "busy": 0}
            phase = getattr(self, "_" + cursor["phase"])
            return await phase(run, cursor)

        return step

    @staticmethod
    def _next(cursor: dict) -> dict:
        return {**cursor, "phase": PHASES[PHASES.index(cursor["phase"]) + 1]}

    async def _link(self, run: JobRun, cursor: dict) -> Step:
        async with self.sessions() as session:
            spotify_link = (
                select(service_links.c.id)
                .where(
                    service_links.c.album_id == albums.c.id,
                    service_links.c.service == "spotify",
                )
                .exists()
            )
            waiting = (
                await session.execute(
                    select(albums.c.id, discoveries.c.title, discoveries.c.artists)
                    .join(discoveries, discoveries.c.album_id == albums.c.id)
                    .where(
                        discoveries.c.workspace_id == run.workspace_id,
                        discoveries.c.state == "interested",
                        ~spotify_link,
                    )
                    .order_by(discoveries.c.decided_at.desc())
                    .limit(LINKS_PER_RUN)
                )
            ).all()
        linked = 0
        if waiting:
            try:
                api = await self.spotify().workspace_api(
                    run.workspace_id, automated=True
                )
            except RejectionError:
                waiting = []
            for album_id, title, credited in waiting:
                try:
                    ref = await _on_spotify(api, title, credited)
                except SpotifyError:
                    break
                if ref:
                    async with self.sessions() as session, session.begin():
                        done = await session.execute(
                            pg_insert(service_links)
                            .values(
                                workspace_id=run.workspace_id,
                                album_id=album_id,
                                service="spotify",
                                ref=ref,
                                matched_by="search",
                            )
                            .on_conflict_do_nothing()
                        )
                        linked += done.rowcount
        return Step({"linked": linked} if linked else {}, False, self._next(cursor))

    async def _web(self, run: JobRun, cursor: dict) -> Step:
        from pydantic_ai import UsageLimits

        from palinsesto.agents.discover import render_discover

        async with self.sessions() as session, session.begin():
            owner = await session.scalar(
                select(workspaces.c.owner_id).where(workspaces.c.id == run.workspace_id)
            )
            taste = await _taste(session, run.workspace_id)
            tune = await desk_repo.tune(session, run.workspace_id)
            key = await model_key_service.key_for(session, owner, self.config)
            zone, ask = (
                await session.execute(
                    select(
                        workspaces.c.time_zone, workspaces.c.discover_guidance
                    ).where(workspaces.c.id == run.workspace_id)
                )
            ).one()
        if full(taste["waiting"]):
            return Step({}, True, cursor)
        try:
            chosen = model_id(self.config)
        except MaestroUnavailableError:
            return Step({}, False, self._next(cursor))
        stub = chosen == STUB_MODEL_ID
        if not stub and (key is None or not self.config.producer_web_tools):
            return Step({}, False, self._next(cursor))
        data = taste["data"]
        brief = data["spin_sessions"][-1]["brief"]
        prompt = render_discover(
            desk_repo.today_in(zone, datetime.now(UTC)).isoformat(),
            brief,
            tune.get("guidance", ""),
            [f"{a}, {t} ({g})" for a, t, g in taste["liked"]],
            [f"{a}, {t} ({g})" for a, t, g in taste["passed"]],
            taste["avoid_genres"],
            ask,
            taste["genres"],
        )
        counts: dict[str, int] = {"searched": 1}
        leads: list[dict] = []
        steer: dict[str, Any] = {}
        try:
            model = self.resolve_model(
                self.config, key, web=True, server_tools=DISCOVER_TOOLS
            )
            async with asyncio.timeout(self.config.producer_reply_timeout):
                result = await self.agent.run(
                    prompt,
                    model=model,
                    usage_limits=UsageLimits(request_limit=REQUEST_LIMIT),
                )
            usage = result.usage
            cost = getattr(usage, "cost", None)
            if cost:
                counts["cost_microusd"] = round(float(cost) * 1_000_000)
            # A model sometimes names an album twice; ask MusicBrainz once.
            # A model sometimes names an album twice; ask MusicBrainz once, and
            # not at all about an artist who already has a card waiting.
            seen: set[tuple[str, str]] = set()
            for lead in result.output.albums:
                name = lead.artist.strip().casefold()
                same = (title_key(lead.title), name)
                if same in seen or name in taste["waiting_artists"]:
                    continue
                seen.add(same)
                url = lead.url if (lead.url or "").startswith("https://") else None
                leads.append(
                    {
                        "via": "web",
                        "section": YOUR_ARTISTS
                        if name in taste["library_artists"]
                        else NEW_ARTISTS,
                        "artist": lead.artist.strip(),
                        "title": lead.title.strip(),
                        "reason": " ".join(lead.reason.split())[:300],
                        "source": " ".join(lead.source.split())[:200],
                        "url": url,
                    }
                )
            if ask.strip():
                steer = asked(result.output)
            log.info(
                "discover_search",
                outcome="success",
                leads=len(leads),
                requests=usage.requests,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            )
        except Exception as problem:
            # The ListenBrainz half still fills the queue.
            log.warning(
                "discover_search", outcome="failure", error=type(problem).__name__
            )
            counts["search_failed"] = 1
        return Step(counts, False, {**self._next(cursor), "leads": leads, **steer})

    async def _fresh(self, run: JobRun, cursor: dict) -> Step:
        """Fresh Releases: new albums by Library artists (Your artists), and by
        neighbours of artists the owner starred, one per seed, at random (New
        artists)."""
        if cursor.get("era"):
            return Step({}, False, self._next(cursor))
        async with self.sessions() as session, session.begin():
            taste = await _taste(session, run.workspace_id)
        closed = taste["passed_artists"] | taste["waiting_artists"]
        starred: dict[str, tuple[str, str]] = {}
        for name, why in taste["seeds"]:
            if name.casefold() not in taste["passed_artists"]:
                starred.setdefault(name.casefold(), (name, why))
        taken = taste["waiting_seeds"] | set(cursor.get("seeded", []))
        pool = [x for key, x in starred.items() if key not in taken]
        seeds = random.sample(pool, min(FRESH_SEEDS, len(pool)))
        skip = (
            taste["library_artists"]
            | closed
            | taste["known_artists"]
            | {lead["artist"].casefold() for lead in cursor["leads"]}
        )
        # Neighbour MBID -> [(name, seed, why)], one per seed it came from.
        near: dict[str, list[tuple[str, str, str]]] = {}
        fresh = []
        sources = self.sources()
        try:
            for seed, why in seeds:
                try:
                    mbid = await sources.artist_mbid(run.workspace_id, seed)
                except RejectionError:
                    mbid = None
                if not mbid:
                    continue
                for artist in await sources.listenbrainz.similar_artists(mbid, 100):
                    if artist.name and artist.name.casefold() not in skip:
                        near.setdefault(artist.mbid, []).append(
                            (artist.name, seed, why)
                        )
            fresh = await sources.listenbrainz.fresh_albums()
        except SourceError as error:
            if error.code == "busy":
                return await self._busy(cursor)
            log.warning("discover_fresh", error=f"{error.service}_{error.code}")
        random.shuffle(fresh)
        mine: list[dict] = []
        theirs: list[dict] = []
        used_seeds: set[str] = set()
        used: set[str] = set()
        for release in fresh:
            if VARIOUS_ARTISTS in release.artist_mbids:
                continue
            own = next(
                (
                    taste["library_mbids"][m]
                    for m in release.artist_mbids
                    if m in taste["library_mbids"]
                ),
                release.artist
                if release.artist.casefold() in taste["library_artists"]
                else None,
            )
            if own is not None:
                key = own.casefold()
                if key in closed or key in used:
                    continue
                used.add(key)
                why = starred.get(key, (own, "an artist in your Library"))[1]
                mine.append(
                    _fresh_lead(release, own, YOUR_ARTISTS, f"New from {own}, {why}.")
                )
                continue
            artist = next((m for m in release.artist_mbids if m in near), None)
            if artist is None or len(theirs) >= FRESH_LEADS:
                continue
            open_seeds = [x for x in near[artist] if x[1].casefold() not in used_seeds]
            name = near[artist][0][0]
            if (
                not open_seeds
                or name.casefold() in used
                or release.artist.casefold() in skip
            ):
                continue
            name, seed, why = open_seeds[0]
            used_seeds.add(seed.casefold())
            used.add(name.casefold())
            theirs.append(
                {
                    **_fresh_lead(
                        release,
                        name,
                        NEW_ARTISTS,
                        f"ListenBrainz listeners play {name} "
                        f"alongside {seed}{', ' + why if why else ''}.",
                    ),
                    "artist_mbid": artist,
                    "seed": seed,
                }
            )
        # Starred and favourite artists first, the rest at random.
        mine.sort(key=lambda x: x["artist"].casefold() not in starred)
        mine = mine[:FRESH_LEADS]
        log.info("discover_fresh", seeds=len(seeds), leads=len(theirs), own=len(mine))
        return Step(
            {},
            False,
            {**self._next(cursor), "leads": turns(cursor["leads"], theirs, mine)},
        )

    async def _similar(self, run: JobRun, cursor: dict) -> Step:
        async with self.sessions() as session, session.begin():
            taste = await _taste(session, run.workspace_id)
        asked_for = cursor.get("seeds", [])
        # The artists the ask named, three neighbours each; else the owner's
        # own, one each, leaving out seeds that already have a card waiting.
        taken = taste["waiting_seeds"] | set(cursor.get("seeded", []))
        start = [(name, "") for name in asked_for] or [
            x
            for x in (
                taste["seeds"][:2] + taste["interested_seeds"][:1] + taste["seeds"][2:]
            )
            if x[0].casefold() not in taken
        ]
        per_seed = NEIGHBOURS if asked_for else 1
        seeds: list[tuple[str, str]] = []
        for name, why in start:
            if name.casefold() in taste["passed_artists"]:
                continue
            if name.casefold() not in {s.casefold() for s, _ in seeds}:
                seeds.append((name, why))
        skip = (
            taste["library_artists"]
            | taste["passed_artists"]
            | taste["known_artists"]
            | {lead["artist"].casefold() for lead in cursor["leads"]}
        )
        leads: list[dict] = []
        sources = self.sources()
        try:
            for seed, why in seeds[:SEEDS]:
                try:
                    mbid = await sources.artist_mbid(run.workspace_id, seed)
                except RejectionError:
                    mbid = None
                if not mbid:
                    continue
                found = 0
                for artist in await sources.listenbrainz.similar_artists(mbid, 12):
                    if found >= per_seed or not artist.name:
                        break
                    if artist.name.casefold() in skip:
                        continue
                    skip.add(artist.name.casefold())
                    leads.append(
                        {
                            "via": "similar",
                            "section": NEW_ARTISTS,
                            "artist": artist.name,
                            "artist_mbid": artist.mbid,
                            "seed": None if asked_for else seed,
                            "reason": f"ListenBrainz listeners play {artist.name} "
                            f"alongside {seed}{', ' + why if why else ''}.",
                            "source": "ListenBrainz",
                            "url": f"https://listenbrainz.org/artist/{artist.mbid}/",
                        }
                    )
                    found += 1
        except SourceError as error:
            if error.code == "busy":
                return await self._busy(cursor)
            # A missing seed or an unreachable ListenBrainz leaves the web leads.
            log.warning("discover_similar", error=f"{error.service}_{error.code}")
        log.info("discover_similar", seeds=min(len(seeds), SEEDS), leads=len(leads))
        # A later pass with no new neighbours would find none the next time either.
        if cursor.get("round", 1) > 1 and not leads:
            return Step({}, True, cursor)
        return Step(
            {},
            False,
            {
                **self._next(cursor),
                "leads": cursor["leads"] + leads,
                "avoid": taste["avoid_genres"],
            },
        )

    async def _busy(self, cursor: dict) -> Step:
        streak = cursor.get("busy", 0) + 1
        if streak >= BUSY_STEPS:
            raise StepError("musicbrainz_busy")
        await asyncio.sleep(self.sources().busy_pause)
        return Step({}, False, {**cursor, "busy": streak})

    async def _match(self, run: JobRun, cursor: dict) -> Step:
        async with self.sessions() as session:
            waiting = dict(
                (
                    await session.execute(
                        select(discoveries.c.section, func.count())
                        .where(discoveries.c.workspace_id == run.workspace_id, SHOWN)
                        .group_by(discoveries.c.section)
                    )
                ).all()
            )
        if full(waiting):
            return Step({}, True, cursor)
        if not cursor["leads"]:
            again = cursor.get("round", 1) + 1
            if again > ROUNDS:
                return Step({}, True, cursor)
            return Step({}, False, {**cursor, "phase": "similar", "round": again})
        lead, rest = cursor["leads"][0], cursor["leads"][1:]
        seed = (lead.get("seed") or "").casefold()
        # A full section, or a seed that already gave a card this batch, needs
        # no MusicBrainz request.
        if waiting.get(lead.get("section", NEW_ARTISTS), 0) >= SECTION_TARGET or (
            seed and seed in cursor.get("seeded", [])
        ):
            return Step({}, False, {**cursor, "leads": rest})
        try:
            row = await self._confirm(
                run.workspace_id, lead, window(cursor), cursor.get("avoid", [])
            )
        except SourceError as error:
            if error.code == "busy":
                return await self._busy(cursor)
            if error.code != "not_found":
                raise StepError(f"{error.service}_{error.code}") from None
            row = None
        nxt = {**cursor, "leads": rest, "busy": 0}
        if row is None:
            return Step({"dropped": 1}, False, nxt)
        async with self.sessions() as session, session.begin():
            done = await session.execute(
                pg_insert(discoveries)
                .values(workspace_id=run.workspace_id, **row)
                .on_conflict_do_nothing()
            )
        if not row["spotify_ref"]:
            return Step({"dropped": 1}, False, nxt)
        if seed and done.rowcount:
            nxt["seeded"] = [*cursor.get("seeded", []), seed]
        return Step({"found": done.rowcount}, False, nxt)

    async def _confirm(
        self, workspace_id: int, lead: dict, dates: tuple[str, str], avoid: list[str]
    ) -> dict | None:
        """The card for a lead once MusicBrainz confirms it is an album first
        released between `dates` that the owner has not seen or passed on."""
        sources = self.sources()
        mb = sources.musicbrainz
        since, until = dates
        if lead.get("mbid"):
            mbid = lead["mbid"]
        elif lead["via"] == "web":
            mbid = await sources.find(lead["title"], lead["artist"])
        else:
            found = [
                g
                for g in await mb.artist_albums(lead["artist_mbid"])
                if g.first_release and since <= full_date(g.first_release) <= until
            ]
            if not found:
                return None
            mbid = max(found, key=lambda g: full_date(g.first_release or "")).mbid
        async with self.sessions() as session:
            if not mbid or await _known(session, workspace_id, mbid):
                return None
        group = await mb.album(mbid)
        if group is None or not group.first_release or group.secondary_types:
            return None
        if not since <= full_date(group.first_release) <= until:
            return None
        names = [n for _, n in group.artists]
        if not names:
            return None
        async with self.sessions() as session:
            if group.mbid != mbid and await _known(session, workspace_id, group.mbid):
                return None
            if await _closed_to(session, workspace_id, group.title, names):
                return None
        genre = genre_from(group.genres) or "unsorted"
        new_artist = lead.get("section", NEW_ARTISTS) == NEW_ARTISTS
        if lead["via"] == "similar" and new_artist and genre in avoid:
            return None
        releases = await mb.releases(group.mbid)
        dated = (
            sorted((x for x in releases if x.date), key=lambda x: x.date) or releases
        )
        if not dated:
            return None
        tracks, seconds = await mb.tracklist(dated[0].mbid)
        if tracks < 1 or seconds < 60:
            return None
        return {
            "mbid": group.mbid,
            "title": group.title[:500],
            "artists": [list(a) for a in group.artists],
            "first_release": group.first_release[:10],
            "genre": genre,
            "tracks": tracks,
            "seconds": seconds,
            "image_url": COVER.format(group.mbid),
            "spotify_ref": next((x.spotify for x in dated if x.spotify), None),
            "reason": lead["reason"],
            "source": lead["source"],
            "source_url": lead.get("url"),
            "via": lead["via"],
            "section": lead.get("section", NEW_ARTISTS),
            "seed": (lead.get("seed") or "")[:300] or None,
        }


async def _known(session, workspace_id: int, mbid: str) -> bool:
    """Whether Discover already showed this release group, or a Library album
    is linked to it."""
    return bool(
        await session.scalar(
            select(
                or_(
                    exists().where(
                        discoveries.c.workspace_id == workspace_id,
                        discoveries.c.mbid == mbid,
                    ),
                    exists().where(
                        service_links.c.workspace_id == workspace_id,
                        service_links.c.service == "musicbrainz",
                        service_links.c.album_id.is_not(None),
                        service_links.c.ref == mbid,
                    ),
                )
            )
        )
    )


async def _closed_to(session, workspace_id: int, title: str, names: list[str]) -> bool:
    """Whether an album with this title by these artists is already in the
    Library, or one of them was passed on Discover, is blocked, or already has
    a card waiting (one per artist in the queue).

    Reads only rows that name one of the artists, so it costs the same however
    long the history; names compare casefolded, as everywhere in Discover."""
    folded = {n.casefold() for n in names}
    lowered = sorted({n.lower() for n in names})
    held = await session.execute(
        select(albums.c.title, artists.c.name)
        .join(album_artists, album_artists.c.album_id == albums.c.id)
        .join(artists, artists.c.id == album_artists.c.artist_id)
        .where(
            albums.c.workspace_id == workspace_id,
            func.lower(artists.c.name).in_(lowered),
        )
    )
    key = title_key(title)
    if any(title_key(t) == key and n.casefold() in folded for t, n in held):
        return True
    credit = func.jsonb_array_elements(
        discoveries.c.artists, type_=JSONB
    ).column_valued("credit")
    passed = await session.scalars(
        select(discoveries.c.artists).where(
            discoveries.c.workspace_id == workspace_id,
            or_(discoveries.c.state == "passed", SHOWN),
            exists(select(credit).where(func.lower(credit[1].astext).in_(lowered))),
        )
    )
    if any(n.casefold() in folded for credited in passed for _, n in credited):
        return True
    blocked = await session.scalars(
        select(artists.c.name).where(
            artists.c.workspace_id == workspace_id,
            func.lower(artists.c.name).in_(lowered),
            artists.c.marked_at.is_not(None),
            artists.c.mark == "blocked",
        )
    )
    if any(n.casefold() in folded for n in blocked):
        return True
    # An artist the owner never marked: their latest verdict from before stars
    # other than Neutral, as repositories/desk.artist_marks reads it.
    latest = await session.execute(
        select(artists.c.name, spin_entries.c.verdict)
        .ext(distinct_on(artists.c.id))
        .join(album_artists, album_artists.c.artist_id == artists.c.id)
        .join(spin_entries, spin_entries.c.album_id == album_artists.c.album_id)
        .join(spin_sessions, spin_sessions.c.id == spin_entries.c.session_id)
        .where(
            artists.c.workspace_id == workspace_id,
            func.lower(artists.c.name).in_(lowered),
            artists.c.marked_at.is_(None),
            spin_sessions.c.closed_at.is_not(None),
            spin_entries.c.verdict.is_not(None),
            spin_entries.c.verdict != "neutral",
        )
        .order_by(
            artists.c.id,
            spin_sessions.c.starts_on.desc(),
            spin_sessions.c.id.desc(),
            spin_entries.c.position.desc(),
        )
    )
    return any(
        verdict == "not_for_me" and n.casefold() in folded for n, verdict in latest
    )


def _fresh_lead(release, artist: str, section: str, reason: str) -> dict:
    """A lead for one Fresh Releases album, by its release group."""
    return {
        "via": "similar",
        "section": section,
        "artist": artist,
        "mbid": release.group_mbid,
        "reason": reason,
        "source": "ListenBrainz",
        "url": f"https://listenbrainz.org/album/{release.group_mbid}/",
    }


def asked(draft) -> dict[str, Any]:
    """What an answer to the owner's ask steers: the years it names, as the
    first-release window, and the artists to start ListenBrainz from."""
    steer: dict[str, Any] = {
        "seeds": [" ".join(s.split())[:200] for s in draft.seed_artists if s.strip()]
    }
    years = [y for y in (draft.from_year, draft.to_year) if y and 1900 <= y <= 2100]
    if years:
        steer["era"] = [f"{min(years):04d}-01-01", f"{max(years):04d}-12-31"]
    return steer


async def _on_spotify(api, title: str, credited) -> str | None:
    """The Spotify ref of one search hit with this title and a credited artist."""
    names = {n.casefold() for _, n in credited}
    query = f"{credited[0][1] if credited else ''} {plain_title(title)}"
    found = await api.search_albums(query.strip())
    hit = next(
        (
            a
            for a in found
            if same_title(a.title, title)
            and names & {n.casefold() for _, n in a.artists}
        ),
        None,
    )
    return hit.ref if hit else None


def settled() -> RejectionError:
    return RejectionError("discovery_settled", "That album is already decided.", 409)


async def _settle(session, row_id: int, **values):
    values.setdefault("decided_at", func.now())
    return (
        (
            await session.execute(
                update(discoveries)
                .where(discoveries.c.id == row_id)
                .values(**values)
                .returning(discoveries)
            )
        )
        .mappings()
        .one()
    )


async def _album_for(session, workspace_id: int, row) -> tuple[int, bool]:
    """The Library album for a discovery: one linked to its MusicBrainz ID or
    another copy of it (`twin`), or a new one built from the card's facts.
    Returns (album id, created)."""
    found = await desk_repo.twin(
        session,
        workspace_id,
        row["title"],
        [name for _, name in row["artists"]],
        mbid=row["mbid"],
    )
    if found is not None:
        return found, False
    album = await session.scalar(
        insert(albums)
        .values(
            workspace_id=workspace_id,
            title=row["title"],
            released=date.fromisoformat(full_date(row["first_release"])),
            tracks=row["tracks"],
            seconds=row["seconds"],
            genre=row["genre"],
            image_url=row["image_url"],
        )
        .returning(albums.c.id)
    )
    credited: list[int] = []
    for mbid, name in row["artists"]:
        artist = await _artist_for(session, workspace_id, mbid, name)
        if artist not in credited:
            credited.append(artist)
    for position, artist in enumerate(credited):
        await session.execute(
            insert(album_artists).values(
                album_id=album, artist_id=artist, position=position
            )
        )
    await session.execute(
        pg_insert(service_links)
        .values(
            workspace_id=workspace_id,
            album_id=album,
            service="musicbrainz",
            ref=row["mbid"],
            matched_by="search",
        )
        .on_conflict_do_nothing()
    )
    return album, True


async def _artist_for(session, workspace_id: int, mbid: str, name: str) -> int:
    """The Library artist for a MusicBrainz artist, matched by link then name."""
    found = await desk_repo.linked(session, workspace_id, "musicbrainz", mbid)
    if found and found["artist_id"]:
        return found["artist_id"]
    artist = await session.scalar(
        select(artists.c.id)
        .where(
            artists.c.workspace_id == workspace_id,
            func.lower(artists.c.name) == name.lower(),
        )
        .order_by(artists.c.id)
        .limit(1)
    )
    if artist is None:
        artist = await session.scalar(
            insert(artists)
            .values(workspace_id=workspace_id, name=name[:300])
            .returning(artists.c.id)
        )
    await session.execute(
        pg_insert(service_links)
        .values(
            workspace_id=workspace_id,
            artist_id=artist,
            service="musicbrainz",
            ref=mbid,
            matched_by="search",
        )
        .on_conflict_do_nothing()
    )
    return artist


async def _used(session, album_id: int) -> bool:
    """Whether an album is in any session."""
    return bool(
        await session.scalar(
            select(
                select(spin_entries.c.id)
                .where(spin_entries.c.album_id == album_id)
                .exists()
            )
        )
    )
