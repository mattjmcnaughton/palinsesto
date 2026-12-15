"""Trails from Favourites: a background job that drafts Picks.

For each album whose latest verdict is Favourite (newest first, at most
FAVOURITE_LIMIT), one job step follows four trails (domains/trails.py) through
MusicBrainz and ListenBrainz, finds each found album in the Library or on
Spotify, and drafts it as a `propose_pick` proposal with interface `trails`.
The owner applies or dismisses each one in the Picks lane, like any proposal.

No model runs: a trail costs only paced source calls (about nine MusicBrainz
and ListenBrainz requests and up to four Spotify searches per Favourite album),
never the owner's OpenRouter key. At most MAX_PENDING trail proposals wait at
a time, and an album already on a lineup, picked or proposed is never drafted.
"""

import asyncio
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import func, insert, select

from palinsesto.domains import candidates as r
from palinsesto.domains import trails as t
from palinsesto.integrations.musicbrainz import ReleaseGroup
from palinsesto.integrations.pacing import SourceError
from palinsesto.integrations.spotify import SpotifyError
from palinsesto.models.accounts import workspaces
from palinsesto.models.producer import proposals
from palinsesto.repositories import jobs
from palinsesto.repositories import producer as producer_repo
from palinsesto.repositories.jobs import JobRun
from palinsesto.services import desk
from palinsesto.services.access import RejectionError, owned_workspace
from palinsesto.services.jobs import Step, StepError
from palinsesto.services.sources import Sources, plain_title, same_title, title_key
from palinsesto.services.spotify import SpotifyConnection
from palinsesto.services.tools import MAX_OPEN

KIND = t.KIND
FAVOURITE_LIMIT = 8
MAX_PENDING = 10
# Label trails look this many years either side of the Favourite album.
SPAN = 1
# How many found albums each trail tries to place before giving up.
TRIES = 2
BUSY_STEPS = 6


@dataclass
class Draft:
    trail: str
    reason: str
    album_id: str | None = None
    spotify: dict | None = None  # {ref, title, artists, year, image_url}
    # A Feature instead of a Pick: its title and its albums, each a Draft.
    feature: str | None = None
    albums: list["Draft"] = field(default_factory=list)


@dataclass
class Scene:
    """What one step knows about the Workspace, read once."""

    data: dict
    desk: r.Desk
    taken_albums: set[str]
    taken_refs: set[str]
    not_for_me_names: set[str]
    library: dict[tuple[str, str], str] = field(default_factory=dict)
    by_ref: dict[str, str] = field(default_factory=dict)


async def scene_of(sessions, workspace_id: int) -> tuple[Scene, int]:
    """The desk, what is already taken, and how many trail drafts wait."""
    async with sessions() as session, session.begin():
        data = await desk.load(session, workspace_id)
        data.pop("connection", None)
        pending = await producer_repo.proposals_of(session, workspace_id)
    domain = desk.domain(data, r.Rules())
    shown = [p["display"] for p in pending if p["tool"] == "propose_pick"]
    # A drafted Feature's albums are taken too.
    shown += [
        a
        for p in pending
        if p["tool"] == "propose_feature"
        for a in p["display"].get("albums") or []
    ]
    taken_albums = (
        t.placed(domain)
        | {p["album_id"] for p in data["picks"]}
        | {d["album_id"] for d in shown if d.get("album_id")}
        | {k for k, a in data["albums"].items() if a["kicked"]}
    )
    taken_refs = {d["spotify_ref"] for d in shown if d.get("spotify_ref")}
    not_for_me = t.not_for_me_artists(domain)
    scene = Scene(
        data,
        domain,
        taken_albums,
        taken_refs,
        {
            data["artists"][a]["name"].casefold()
            for a in not_for_me
            if a in data["artists"]
        },
    )
    for album_id, album in data["albums"].items():
        for a in album["artist_ids"]:
            name = data["artists"][a]["name"].casefold()
            scene.library.setdefault((title_key(album["title"]), name), album_id)
        for link in album["links"]:
            if link["service"] == "spotify":
                scene.by_ref[link["ref"]] = album_id
    waiting = sum(1 for p in pending if p["interface"] == "trails")
    return scene, waiting


class Trails:
    def __init__(self, sessions, config, sources: Sources, spotify: SpotifyConnection):
        self.sessions, self.config = sessions, config
        self.sources, self.spotify = sources, spotify

    async def start(self, actor, workspace_uuid) -> tuple[UUID, bool]:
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

    async def cancel(self, actor, workspace_uuid) -> None:
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
            latest = await jobs.latest(
                session,
                workspace["id"],
                KIND,
                stale_after=self.config.job_stale_after,
            )
            if latest:
                await jobs.cancel(session, workspace["id"], latest["uuid"])


class Follow:
    """One step's walk from one Favourite album."""

    def __init__(
        self, trails: Trails, workspace_id: int, scene: Scene, start: t.Favourite
    ):
        self.trails, self.workspace_id = trails, workspace_id
        self.scene, self.start = scene, start
        self.mb = trails.sources.musicbrainz
        album = scene.data["albums"][start.album_id]
        self.album = album
        self.artists = [scene.data["artists"][a]["name"] for a in album["artist_ids"]]
        self.own = {n.casefold() for n in self.artists}
        self.year = int(album["released"][:4])
        self.api = None
        self.spotify_refused = False

    async def run(self) -> list[Draft]:
        drafts: list[Draft] = []
        group = await self._group()
        if group is not None:
            self.year = group.year or self.year
            releases = await self.mb.releases(group.mbid)
            dated = (
                sorted((x for x in releases if x.date), key=lambda x: (x.date, x.mbid))
                or releases
            )
            drafts += await self._label(group, dated)
            if dated:
                drafts += await self._player(group, dated[0].mbid)
            drafts += await self._similar()
        found = t.same_year(self.scene.desk, self.start, self.scene.taken_albums)
        if found:
            self.scene.taken_albums.add(found)
            drafts.append(
                Draft(
                    "year",
                    t.year_reason(
                        int(self.album["released"][:4]),
                        self.album["genre"],
                        self.album["title"],
                        self.start,
                    ),
                    album_id=found,
                )
            )
        return drafts

    async def _group(self) -> ReleaseGroup | None:
        mbid = next(
            (x["ref"] for x in self.album["links"] if x["service"] == "musicbrainz"),
            None,
        )
        try:
            return await self.trails.sources.match(
                self.album["title"], self.artists[0] if self.artists else None, mbid
            )
        except SourceError as error:
            if error.code == "not_found":
                return None
            raise

    async def _label(self, group: ReleaseGroup, releases) -> list[Draft]:
        label = next((x.labels[0] for x in releases if x.labels), None)
        if label is None:
            return []
        found = await self.mb.label_albums(label[0], self.year - SPAN, self.year + SPAN)
        fits = [
            g
            for g in found
            if g.mbid != group.mbid
            and not g.secondary_types
            and not ({n.casefold() for _, n in g.artists} & self.own)
        ]
        # The Favourite album and one or two from its label play as a Feature.
        placed: list[tuple[Draft, ReleaseGroup]] = []
        for g in t.nearest(fits, self.year)[: TRIES + 2]:
            draft = await self._place(g, "label", lambda: "")
            if draft:
                placed.append((draft, g))
            if len(placed) == 2:
                break
        if not placed:
            return []
        start = Draft("label", "", album_id=self.start.album_id)
        return [
            Draft(
                "label",
                t.feature_reason(
                    label[1],
                    self.album["title"],
                    self.start,
                    [(g.title, g.year) for _, g in placed],
                ),
                feature=t.feature_title(label[1], self.year),
                albums=[start, *(d for d, _ in placed)],
            )
        ]

    async def _player(self, group: ReleaseGroup, release_mbid: str) -> list[Draft]:
        people = await self.mb.players(release_mbid)
        people = [p for p in people if p.name.casefold() not in self.own][:TRIES]
        # Players before producers: players() sorts them that way.
        for person in people:
            if person.name.casefold() in self.scene.not_for_me_names:
                continue
            found = await self.mb.artist_albums(person.mbid)
            fits = [g for g in found if g.mbid != group.mbid]
            for g in t.nearest(fits, self.year)[:TRIES]:
                draft = await self._place(
                    g,
                    "player",
                    lambda person=person: t.player_reason(
                        person.name, person.role, self.album["title"], self.start
                    ),
                )
                if draft:
                    return [draft]
        return []

    async def _similar(self) -> list[Draft]:
        if not self.artists:
            return []
        lead = self.artists[0]
        try:
            mbid = await self.trails.sources.artist_mbid(self.workspace_id, lead)
        except RejectionError:
            return []
        if mbid is None:
            return []
        similar = await self.trails.sources.listenbrainz.similar_artists(mbid, 10)
        people = [
            a
            for a in similar
            if a.name.casefold() not in self.own | self.scene.not_for_me_names
        ][:TRIES]
        for person in people:
            found = await self.mb.artist_albums(person.mbid)
            for g in t.nearest(found, self.year)[:TRIES]:
                draft = await self._place(
                    g,
                    "similar",
                    lambda person=person: t.similar_reason(
                        person.name, lead, self.album["title"], self.start
                    ),
                )
                if draft:
                    return [draft]
        return []

    async def _place(self, group: ReleaseGroup, trail: str, reason) -> Draft | None:
        """The found album in the Library, else on Spotify; None if taken."""
        names = [n for _, n in group.artists]
        if not names or {n.casefold() for n in names} & self.scene.not_for_me_names:
            return None
        key = title_key(group.title)
        album_id = next(
            (
                self.scene.library[(key, n.casefold())]
                for n in names
                if (key, n.casefold()) in self.scene.library
            ),
            None,
        )
        if album_id is None:
            remote = await self._spotify(group, names)
            if remote is None:
                return None
            album_id = self.scene.by_ref.get(remote["ref"])
            if album_id is None:
                if remote["ref"] in self.scene.taken_refs:
                    return None
                self.scene.taken_refs.add(remote["ref"])
                return Draft(trail, reason(), spotify=remote)
        if album_id in self.scene.taken_albums:
            return None
        self.scene.taken_albums.add(album_id)
        return Draft(trail, reason(), album_id=album_id)

    async def _spotify(self, group: ReleaseGroup, names: list[str]) -> dict | None:
        if self.spotify_refused:
            return None
        try:
            if self.api is None:
                self.api = await self.trails.spotify.workspace_api(
                    self.workspace_id, background=True
                )
            found = await self.api.search_albums(
                f"{names[0]} {plain_title(group.title)}"
            )
        except (RejectionError, SpotifyError):
            # Not connected, or Spotify refused: library trails still count.
            self.spotify_refused = True
            return None
        wanted = {n.casefold() for n in names}
        for remote in found:
            if same_title(remote.title, group.title) and wanted & {
                n.casefold() for _, n in remote.artists
            }:
                return {
                    "ref": remote.ref,
                    "title": remote.title,
                    "artists": [n for _, n in remote.artists],
                    "year": remote.released.year,
                    "image_url": remote.image_url,
                }
        return None


async def store(sessions, workspace_id: int, scene: Scene, drafts: list[Draft]) -> int:
    """Draft each found album as a proposal, under the Workspace lock."""
    stored = 0
    async with sessions() as session, session.begin():
        await session.execute(
            select(workspaces.c.id)
            .where(workspaces.c.id == workspace_id)
            .with_for_update()
        )
        counts = dict(
            (
                await session.execute(
                    select(proposals.c.interface, func.count())
                    .where(
                        proposals.c.workspace_id == workspace_id,
                        proposals.c.state == "pending",
                    )
                    .group_by(proposals.c.interface)
                )
            ).all()
        )
        waiting, total = counts.get("trails", 0), sum(counts.values())
        for draft in drafts:
            if waiting >= MAX_PENDING or total >= MAX_OPEN:
                break
            if draft.feature:
                shown = [shown_of(scene, d) for d in draft.albums]
                given = {
                    "title": draft.feature,
                    "reason": draft.reason,
                    "albums": [
                        {"album_id": a["album_id"], "spotify_ref": a["spotify_ref"]}
                        for a in shown
                    ],
                }
                await session.execute(
                    insert(proposals).values(
                        workspace_id=workspace_id,
                        interface="trails",
                        tool="propose_feature",
                        input=given,
                        display={
                            "title": draft.feature,
                            "artists": [],
                            "reason": draft.reason,
                            "albums": shown,
                            "trail": draft.trail,
                        },
                    )
                )
                waiting, total, stored = waiting + 1, total + 1, stored + 1
                continue
            if draft.album_id:
                album = scene.data["albums"][draft.album_id]
                display = {
                    "album_id": draft.album_id,
                    "title": album["title"],
                    "artists": [
                        scene.data["artists"][a]["name"] for a in album["artist_ids"]
                    ],
                    "year": int(album["released"][:4]),
                    "genre": album["genre"],
                    "image_url": album["image_url"],
                }
                given = {"album_id": draft.album_id, "spotify_ref": None}
            else:
                remote = draft.spotify or {}
                display = {
                    "spotify_ref": remote["ref"],
                    "title": remote["title"],
                    "artists": remote["artists"],
                    "year": remote["year"],
                    "genre": None,
                    "image_url": remote["image_url"],
                }
                given = {"album_id": None, "spotify_ref": remote["ref"]}
            await session.execute(
                insert(proposals).values(
                    workspace_id=workspace_id,
                    interface="trails",
                    tool="propose_pick",
                    input={**given, "reason": draft.reason},
                    display={**display, "reason": draft.reason, "trail": draft.trail},
                )
            )
            waiting, total, stored = waiting + 1, total + 1, stored + 1
    return stored


def shown_of(scene: Scene, draft: Draft) -> dict:
    """One Feature album as a proposal card shows it."""
    if draft.album_id:
        album = scene.data["albums"][draft.album_id]
        return {
            "album_id": draft.album_id,
            "spotify_ref": None,
            "title": album["title"],
            "artists": [scene.data["artists"][a]["name"] for a in album["artist_ids"]],
            "year": int(album["released"][:4]),
            "image_url": album["image_url"],
        }
    remote = draft.spotify or {}
    return {
        "album_id": None,
        "spotify_ref": remote["ref"],
        "title": remote["title"],
        "artists": remote["artists"],
        "year": remote["year"],
        "image_url": remote["image_url"],
    }


def trail_step(trails: Trails, busy_pause: float = 20.0):
    """The step handler for KIND: follow every trail from one Favourite album.

    The cursor holds the Favourite albums done, so a restart resumes. A busy
    source pauses the step and retries the same album.
    """

    async def step(run: JobRun) -> Step:
        cursor = run.cursor or {"done": [], "busy": 0}
        scene, waiting = await scene_of(trails.sessions, run.workspace_id)
        starts = [
            f
            for f in t.favourites(scene.desk)[:FAVOURITE_LIMIT]
            if f.album_id not in cursor["done"]
        ]
        if waiting >= MAX_PENDING or not starts:
            return Step({}, True, cursor)
        follow = Follow(trails, run.workspace_id, scene, starts[0])
        try:
            drafts = await follow.run()
        except SourceError as error:
            if error.code != "busy":
                raise StepError(f"{error.service}_{error.code}") from None
            streak = cursor.get("busy", 0) + 1
            if streak >= BUSY_STEPS:
                raise StepError(f"{error.service}_busy") from None
            await asyncio.sleep(busy_pause)
            return Step({}, False, {**cursor, "busy": streak})
        drafted = await store(trails.sessions, run.workspace_id, scene, drafts)
        done = [*cursor["done"], starts[0].album_id]
        return Step(
            {"followed": 1, "drafted": drafted}, False, {"done": done, "busy": 0}
        )

    return step
