"""The tool catalog: one set of tools served as REST, MCP and the Maestro.

After Accanto's and Koach's catalogs. Each tool is an input model and an async
function `(context, input) -> dict`. Reads call the desk and Spotify services;
writes never change the desk. Every write an agent makes is drafted as a
proposal (a Pick or a genre) or a proposed memory, which only the owner can
apply, in Palinsesto (services/maestro.py). There is no mode that lets an
agent write directly.

Text that did not come from the owner (album and artist names from Spotify,
entry notes, reasons the Maestro wrote) is returned as {"untrusted": "..."}, so
the model treats it as data, never as instructions. The owner's Listening
notes and the memories they approved come as {"owner_text": "..."}.

Credentials, the model key, API keys and sign-in have no tool.
"""

from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, insert, select

from palinsesto.domains.candidates import GENRE_NAMES
from palinsesto.domains.genres import genre_from
from palinsesto.domains.playlist_names import session_name
from palinsesto.models.maestro import memories, proposals
from palinsesto.repositories import desk as desk_repo
from palinsesto.repositories import maestro as repo
from palinsesto.services import desk
from palinsesto.services.access import (
    AuthenticatedActor,
    RejectionError,
    owned_workspace,
)
from palinsesto.services.sources import plain_title, same_title

# The most pending proposals and proposed memories an agent may leave open.
MAX_OPEN = 30
GENRE_SLUG = r"^[a-z][a-z0-9-]{1,39}$"
SPOTIFY_ALBUM = r"^spotify:album:[0-9A-Za-z]{22}$"


def untrusted(text: str | None) -> dict | None:
    return None if text is None else {"untrusted": text}


def owner_text(text: str) -> dict:
    return {"owner_text": text}


@dataclass(frozen=True)
class ToolContext:
    sessions: Any
    actor: AuthenticatedActor
    workspace_uuid: UUID
    # SpotifyConnection for this request (services/spotify.py).
    spotify: Any
    # Sources: MusicBrainz, ListenBrainz and Wikidata (services/sources.py).
    sources: Any


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class CatalogTool:
    name: str
    description: str
    input: type[ToolInput]
    run: Callable[[ToolContext, Any], Awaitable[dict]]
    writes: bool = False


async def tune(session, workspace_id: int) -> dict:
    """The owner's guidance and Tune settings, as the Workspace stores them."""
    return dict(await desk_repo.tune(session, workspace_id))


# --- reads ----------------------------------------------------------------------


async def _desk(context: ToolContext) -> dict:
    async with context.sessions() as session:
        return await desk.read(session, context.actor, context.workspace_uuid)


def _refuse_kicked(data: dict, choice: "PickInput | FeatureAlbum") -> None:
    """Agents never propose an album the owner kicked out."""
    for key, album in data["albums"].items():
        if album["kicked"] and (
            key == str(choice.album_id)
            or any(link["ref"] == choice.spotify_ref for link in album["links"])
        ):
            raise RejectionError(
                "album_kicked", "The owner kicked that album out.", 409
            )


# The owner's ask from History, as agents read it.
AGAIN = {"soon": "play_again_soon", "must": "must_include", "week": "keep_all_week"}
# What propose_include asks for, as the album stores it.
KEEP = {"must_include": "must", "keep_all_week": "week"}


def _album(data: dict, album_id: str, **extra) -> dict:
    album = data["albums"][album_id]
    return {
        "album_id": album_id,
        "title": untrusted(album["title"]),
        "artists": [
            untrusted(data["artists"][a]["name"])
            for a in album["artist_ids"]
            if a in data["artists"]
        ],
        "year": int(album["released"][:4]),
        "minutes": round(album["seconds"] / 60),
        "genre": album["genre"],
        **({"again": AGAIN[album["again"]]} if album.get("again") else {}),
        **extra,
    }


class NoInput(ToolInput):
    pass


async def read_session(context: ToolContext, _: NoInput) -> dict:
    data = await _desk(context)
    current = data["spin_sessions"][-1]
    by_lane: dict[str, list] = {}
    for c in data["candidates"]:
        if c["album_id"] in current["skipped"]:
            continue
        by_lane.setdefault(c["lane"], []).append(c)
    return {
        "session": session_name(current, data["playlist_names"]),
        "starts_on": current["starts_on"],
        "finalized": current["finalized"],
        "brief": owner_text(current["brief"]),
        "lineup": [
            _album(
                data,
                e["album_id"],
                lane=e["lane"],
                reason=untrusted(e["reason"]),
                pinned=e["album_id"] in current["pinned"],
            )
            for e in current["entries"]
        ],
        "checks": [
            {"rule": c["label"], "ok": c["ok"], "value": c["value"]}
            for c in data["checks"]
        ],
        "candidates": {
            lane: {
                "count": len(found),
                "top": [
                    _album(data, c["album_id"], reason=untrusted(c["reason"]))
                    for c in found[:5]
                ],
            }
            for lane, found in by_lane.items()
        },
        "asked_back": [
            _album(data, k)
            for k, a in data["albums"].items()
            if a.get("again") and not a["kicked"]
        ][:20],
        "library_size": len(data["albums"]),
    }


class SearchLibraryInput(ToolInput):
    query: str = Field(
        default="", max_length=200, description="Words in a title or artist name."
    )
    genre: str | None = Field(default=None, pattern=GENRE_SLUG)
    limit: int = Field(default=20, ge=1, le=50)


async def search_library(context: ToolContext, args: SearchLibraryInput) -> dict:
    data = await _desk(context)
    words = args.query.casefold().split()
    picked = {p["album_id"] for p in data["picks"]}
    played: dict[str, list] = {}
    for session in data["spin_sessions"]:
        if session["closed"] and not session["played"]:
            continue
        for e in session["entries"]:
            played.setdefault(e["album_id"], []).append(
                {
                    "session": session["starts_on"],
                    "stars": e["stars"],
                    "missed": e["missed"],
                }
            )
    found = []
    for album_id, album in data["albums"].items():
        if album["kicked"]:
            continue
        names = " ".join(
            [album["title"], *(data["artists"][a]["name"] for a in album["artist_ids"])]
        ).casefold()
        if any(w not in names for w in words):
            continue
        if args.genre and album["genre"] != args.genre:
            continue
        found.append(
            _album(
                data,
                album_id,
                played=played.get(album_id, []),
                is_pick=album_id in picked,
            )
        )
    found.sort(key=lambda a: a["title"]["untrusted"].casefold())
    return {"total": len(found), "albums": found[: args.limit]}


async def read_taste(context: ToolContext, _: NoInput) -> dict:
    """The owner's Tune (sliders, limits and guidance), approved memories,
    and facts from the history."""
    data = await _desk(context)
    async with context.sessions() as session, session.begin():
        workspace = await owned_workspace(
            session, context.actor, context.workspace_uuid
        )
        tuned = await desk.standing_tune(session, workspace["id"])
        kept = await repo.memories_of(session, context.actor.user_id, ("kept",))
    genres: Counter[str] = Counter()
    closed = [w for w in data["spin_sessions"] if w["played"]]
    played_entries = [e for w in closed for e in w["entries"] if not e["missed"]]
    for e in played_entries:
        if album := data["albums"].get(e["album_id"]):
            genres[album["genre"]] += 1
    five_stars = [
        _album(data, e["album_id"])
        for e in played_entries
        if e["stars"] == 5 and e["album_id"] in data["albums"]
    ]

    def marked(mark: str) -> list:
        return [
            untrusted(a["name"]) for a in data["artists"].values() if a["mark"] == mark
        ][:30]

    played = sum(genres.values())
    return {
        "guidance": owner_text(tuned.get("guidance", "")),
        "tune": {k: v for k, v in tuned.items() if k != "guidance"},
        "memories": [owner_text(m["text"]) for m in kept],
        "history": {
            "closed_sessions": len(closed),
            "five_star_albums": five_stars[:30],
            "favourite_artists": marked("favourite"),
            "blocked_artists": marked("blocked"),
            "genre_mix": {
                GENRE_NAMES.get(g, g): f"{round(n * 100 / played)}%"
                for g, n in genres.most_common()
            }
            if played
            else {},
        },
        "stats": _stats(data),
    }


def _stats(data: dict) -> dict:
    """The desk's stats, with names the Maestro can read."""
    stats = data["stats"]
    return {
        "window_weeks": stats["window_weeks"],
        "closed_sessions": stats["closed_sessions"],
        "played": stats["played"],
        "rated": stats["rated"],
        # Each lane's plays, with how many got 1 to 5 stars and how many none.
        "lane_stars": stats["lanes"],
        "rules_held": [
            {k: row[k] for k in ("label", "met", "sessions", "average")}
            for row in stats["rules"]
        ],
        "wearing_out_artists": [
            {
                "artist": untrusted(a["name"]),
                "plays": a["plays"],
                "stars": a["stars"],
            }
            for a in stats["worn_artists"]
        ],
        "wearing_out_genres": stats["worn_genres"],
        "five_stars_due": [
            _album(
                data,
                due["album_id"],
                due_in_weeks=due["due_in"],
                rated_on=due["rated_on"],
            )
            for due in stats["five_stars_due"]
        ],
    }


class HistoryInput(ToolInput):
    sessions: int = Field(
        default=12, ge=1, le=120, description="Sessions in History, newest first."
    )


async def read_history(context: ToolContext, args: HistoryInput) -> dict:
    data = await _desk(context)
    closed = [w for w in data["spin_sessions"] if w["played"]][-args.sessions :]
    return {
        "spin_sessions": [
            {
                "session": session_name(w, data["playlist_names"]),
                "starts_on": w["starts_on"],
                "entries": [
                    _album(
                        data,
                        e["album_id"],
                        lane=e["lane"],
                        stars=e["stars"],
                        missed=e["missed"],
                        note=untrusted(e["note"]) if e["note"] else None,
                    )
                    for e in w["entries"]
                ],
            }
            for w in reversed(closed)
        ]
    }


class SpotifySearchInput(ToolInput):
    query: str = Field(min_length=1, max_length=200)


async def search_spotify(context: ToolContext, args: SpotifySearchInput) -> dict:
    found = await context.spotify.search(
        context.actor, context.workspace_uuid, args.query
    )
    return {
        "albums": [
            {
                "spotify_ref": a["ref"],
                "title": untrusted(a["title"]),
                "artists": [untrusted(n) for n in a["artists"]],
                "year": int(a["released"][:4]),
                "tracks": a["tracks"],
                "in_library": a["in_library"],
            }
            for a in found
        ]
    }


# --- music sources: MusicBrainz, ListenBrainz, Wikidata (services/sources.py) --


def _release_group(group) -> dict:
    year = (group.first_release or "")[:4]
    return {
        "musicbrainz_id": group.mbid,
        "title": untrusted(group.title),
        "artists": [untrusted(name) for _, name in group.artists],
        "year": int(year) if year.isdigit() else None,
        "type": group.primary_type,
    }


def _library_album(data: dict, album_id: UUID) -> tuple[dict, str | None, str | None]:
    """A Library album, its first artist's name and its MusicBrainz ID."""
    album = data["albums"].get(str(album_id))
    if album is None:
        raise RejectionError("album_not_found", "No such album.", 404)
    names = [data["artists"][a]["name"] for a in album["artist_ids"]]
    mbid = next(
        (link["ref"] for link in album["links"] if link["service"] == "musicbrainz"),
        None,
    )
    return album, (names[0] if names else None), mbid


class MusicBrainzAlbumInput(ToolInput):
    album_id: UUID | None = Field(default=None, description="An album in the Library.")
    title: str | None = Field(
        default=None, max_length=300, description="An album title from elsewhere."
    )
    artist: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def one_album(self):
        if (self.album_id is None) == (self.title is None):
            raise ValueError("Give exactly one of album_id or title.")
        return self


async def musicbrainz_album(context: ToolContext, args: MusicBrainzAlbumInput) -> dict:
    title, artist, mbid = args.title, args.artist, None
    if args.album_id is not None:
        album, artist, mbid = _library_album(await _desk(context), args.album_id)
        title = album["title"]
    sources = context.sources
    group = await sources.guard(sources.match(title or "", artist, mbid))
    if group is None:
        return {"found": False, "note": "MusicBrainz has no confident match."}
    return {
        "found": True,
        **_release_group(group),
        "genres": [{"name": untrusted(n), "votes": v} for n, v in group.genres],
        "suggested_genre": genre_from(group.genres),
    }


class GenreAlbumsInput(ToolInput):
    genre: str = Field(
        min_length=2,
        max_length=60,
        description="A MusicBrainz genre, such as 'roots reggae' or 'spiritual jazz'.",
    )
    limit: int = Field(default=15, ge=1, le=25)


async def albums_for_genre(context: ToolContext, args: GenreAlbumsInput) -> dict:
    sources = context.sources
    found = await sources.guard(
        sources.musicbrainz.albums_by_tag(args.genre, args.limit)
    )
    return {
        "albums": [_release_group(g) for g in found],
        "source": "MusicBrainz genre votes; not ranked by popularity or quality.",
    }


class SimilarArtistsInput(ToolInput):
    artist: str = Field(min_length=1, max_length=300)
    limit: int = Field(default=15, ge=1, le=30)


async def similar_artists(context: ToolContext, args: SimilarArtistsInput) -> dict:
    data = await _desk(context)
    async with context.sessions() as session, session.begin():
        workspace = await owned_workspace(
            session, context.actor, context.workspace_uuid
        )
    sources = context.sources
    mbid = await sources.artist_mbid(workspace["id"], args.artist)
    if mbid is None:
        return {"found": False, "note": "MusicBrainz has no confident match."}
    found = await sources.guard(sources.listenbrainz.similar_artists(mbid, args.limit))
    library = {a["name"].casefold() for a in data["artists"].values()}
    return {
        "found": True,
        "artist_musicbrainz_id": mbid,
        "similar": [
            {
                "name": untrusted(a.name),
                "score": a.score,
                "in_library": a.name.casefold() in library,
            }
            for a in found
        ],
        "source": "ListenBrainz, from artists played in the same listening sessions.",
    }


class AwardsInput(ToolInput):
    award: str | None = Field(
        default=None,
        min_length=3,
        max_length=200,
        description="An award's name, such as 'Grammy Award for Best Reggae Album'.",
    )
    year: int | None = Field(default=None, ge=1900, le=2100)
    album_id: UUID | None = Field(default=None, description="An album in the Library.")
    artist: str | None = Field(default=None, min_length=1, max_length=300)

    @model_validator(mode="after")
    def one_subject(self):
        given = [x for x in (self.award, self.album_id, self.artist) if x is not None]
        if len(given) != 1:
            raise ValueError("Give exactly one of award, album_id or artist.")
        if self.year is not None and self.award is None:
            raise ValueError("year goes with award only.")
        return self


async def awards(context: ToolContext, args: AwardsInput) -> dict:
    sources = context.sources
    wikidata = sources.wikidata
    head: dict = {}
    if args.award is not None:
        hits = await sources.guard(wikidata.find(args.award, 3))
        if not hits:
            return {"found": False, "note": "Wikidata has no award by that name."}
        head = {"award": untrusted(hits[0].label)}
        rows = await sources.guard(wikidata.honorees(hits[0].qid, args.year))
    elif args.album_id is not None:
        album, artist, mbid = _library_album(await _desk(context), args.album_id)
        if mbid is None:
            group = await sources.guard(sources.match(album["title"], artist))
            mbid = group.mbid if group else None
        if mbid is None:
            return {"found": False, "note": "MusicBrainz has no confident match."}
        rows = await sources.guard(wikidata.awards_of(album_mbid=UUID(mbid)))
    else:
        async with context.sessions() as session, session.begin():
            workspace = await owned_workspace(
                session, context.actor, context.workspace_uuid
            )
        mbid = await sources.artist_mbid(workspace["id"], args.artist or "")
        if mbid is None:
            return {"found": False, "note": "MusicBrainz has no confident match."}
        rows = await sources.guard(wikidata.awards_of(artist_mbid=UUID(mbid)))
    return {
        "found": True,
        **head,
        "results": [
            {
                "award": untrusted(r.award),
                "outcome": r.outcome,
                "year": r.year,
                "subject": untrusted(r.subject),
                "album": untrusted(r.work)
                if r.work
                else (untrusted(r.subject) if r.subject_is_album else None),
            }
            for r in rows
        ],
        "source": "Wikidata; it can be incomplete, so say so before relying on it.",
    }


class AlbumRef(ToolInput):
    artist: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=300)


class MatchAlbumsInput(ToolInput):
    albums: list[AlbumRef] = Field(min_length=1, max_length=25)


def _title_key(title: str) -> str:
    return "".join(ch for ch in plain_title(title).casefold() if ch.isalnum())


async def match_albums(context: ToolContext, args: MatchAlbumsInput) -> dict:
    """Albums named elsewhere: the Library first, then one Spotify search each."""
    data = await _desk(context)
    library: dict[tuple[str, str], str] = {}
    for album_id, album in data["albums"].items():
        for a in album["artist_ids"]:
            name = data["artists"][a]["name"].casefold()
            library.setdefault((_title_key(album["title"]), name), album_id)
    results, refused = [], None
    for ref in args.albums:
        shown = {"artist": untrusted(ref.artist), "title": untrusted(ref.title)}
        album_id = library.get((_title_key(ref.title), ref.artist.casefold()))
        if album_id and data["albums"][album_id]["kicked"]:
            results.append({**shown, "in_library": True, "kicked": True})
            continue
        if album_id:
            results.append({**shown, "in_library": True, "album_id": album_id})
            continue
        spotify_ref = None
        if refused is None:
            try:
                found = await context.spotify.search(
                    context.actor,
                    context.workspace_uuid,
                    f"{ref.artist} {plain_title(ref.title)}",
                )
            except RejectionError as error:
                if not error.code.startswith("spotify_"):
                    raise
                refused, found = error.code, []
            spotify_ref = next(
                (
                    a["ref"]
                    for a in found
                    if same_title(a["title"], ref.title)
                    and ref.artist.casefold() in {n.casefold() for n in a["artists"]}
                ),
                None,
            )
        results.append({**shown, "in_library": False, "spotify_ref": spotify_ref})
    return {
        "albums": results,
        "matched": sum(1 for r in results if r.get("album_id") or r.get("spotify_ref")),
        **({"spotify": refused} if refused else {}),
    }


async def list_proposals(context: ToolContext, _: NoInput) -> dict:
    async with context.sessions() as session, session.begin():
        workspace = await owned_workspace(
            session, context.actor, context.workspace_uuid
        )
        pending = await repo.proposals_of(session, workspace["id"])
        proposed = await repo.memories_of(session, context.actor.user_id, ("proposed",))
    return {
        "proposals": [
            {"id": str(p["uuid"]), "tool": p["tool"], **_untrusted_display(p)}
            for p in pending
        ],
        "proposed_memories": [
            {"id": str(m["uuid"]), "text": untrusted(m["text"])} for m in proposed
        ],
    }


def _untrusted_display(row) -> dict:
    shown = row["display"]
    return {
        "title": untrusted(shown.get("title")),
        "artists": [untrusted(a) for a in shown.get("artists", [])],
        "reason": untrusted(shown.get("reason")),
    }


# --- writes: drafted only -------------------------------------------------------


class PickInput(ToolInput):
    album_id: UUID | None = Field(
        default=None, description="An album already in the Library."
    )
    spotify_ref: str | None = Field(
        default=None,
        pattern=SPOTIFY_ALBUM,
        description="A Spotify album from search_spotify, imported when applied.",
    )
    reason: str = Field(
        min_length=3,
        max_length=300,
        description=(
            "One sentence naming the source and why it fits, such as "
            '"#12 on Pitchfork\'s 2020 list. Dub, like albums you kept."'
        ),
    )

    @model_validator(mode="after")
    def one_album(self):
        if (self.album_id is None) == (self.spotify_ref is None):
            raise ValueError("Give exactly one of album_id or spotify_ref.")
        return self


class FeatureAlbum(ToolInput):
    album_id: UUID | None = Field(default=None, description="A Library album.")
    spotify_ref: str | None = Field(
        default=None,
        pattern=SPOTIFY_ALBUM,
        description="A Spotify album from search_spotify, imported when applied.",
    )

    @model_validator(mode="after")
    def one_album(self):
        if (self.album_id is None) == (self.spotify_ref is None):
            raise ValueError("Give exactly one of album_id or spotify_ref.")
        return self


class FeatureInput(ToolInput):
    title: str = Field(
        min_length=3,
        max_length=60,
        description="The theme, short: 'Blue Note, 1965' or 'Lagos 1973'.",
    )
    albums: list[FeatureAlbum] = Field(min_length=2, max_length=3)
    reason: str = Field(
        min_length=3,
        max_length=300,
        description="One sentence naming the source that ties these albums together.",
    )


class GenreInput(ToolInput):
    album_id: UUID
    genre: str = Field(
        pattern=GENRE_SLUG,
        description="A lowercase genre slug, such as jazz, reggae or dub.",
    )


# Every part of Tune a change can set, in the order the Tune screen shows them.
TUNE_KEYS = (*desk.SLIDERS, *desk.LIMITS, "guidance")
GUIDANCE_LIMIT = 8000


def _number(low: int, high: int, text: str):
    return Field(default=None, ge=low, le=high, description=text)


class TuneChange(ToolInput):
    """A change to Tune: sliders, limits and the guidance. Fields left out stay."""

    discovery: int | None = _number(0, 100, "0 familiar, 100 experimental; 50 even.")
    era: int | None = _number(0, 100, "Release date: 0 older, 100 newer.")
    variety: int | None = _number(0, 100, "Genre variety: 0 focused, 100 eclectic.")
    album_length: int | None = _number(0, 100, "0 short albums, 100 long.")
    track_length: int | None = _number(0, 100, "Track length: 0 short, 100 long.")
    hours: int | None = _number(1, 12, "Target length of a session, in hours.")
    min_hours: int | None = _number(1, 12, "Limit: shortest session, in hours.")
    max_hours: int | None = _number(2, 16, "Limit: longest session, in hours.")
    min_new_releases: int | None = _number(0, 10, "Limit: New releases each session.")
    min_first_plays: int | None = _number(0, 10, "Limit: First plays each session.")
    min_five_star_albums: int | None = _number(
        0, 10, "Limit: five-star albums each session."
    )
    max_genre_share: int | None = _number(
        10, 100, "Limit: largest genre share, percent of the session."
    )
    no_repeat_artist: bool | None = Field(
        default=None, description="Limit: no artist twice in one session."
    )
    five_star_cooldown_weeks: int | None = _number(
        1, 52, "Limit: weeks before a five-star album comes back."
    )
    new_release_window_days: int | None = _number(
        7, 90, "Limit: days a release stays new."
    )
    guidance: str | None = Field(
        default=None,
        max_length=GUIDANCE_LIMIT,
        description=(
            "The whole new guidance, replacing it. Only to reword or remove a "
            "line; keep every line the owner did not ask to change."
        ),
    )
    add_to_guidance: str | None = Field(
        default=None,
        min_length=3,
        max_length=300,
        description=(
            "One line added to the end of the guidance, such as "
            '"- Open every session with a worship album."'
        ),
    )
    reason: str = Field(
        min_length=3,
        max_length=200,
        description="What the owner asked for, in a few words.",
    )

    @model_validator(mode="after")
    def something(self):
        if self.guidance is not None and self.add_to_guidance is not None:
            raise ValueError("Give guidance or add_to_guidance, not both.")
        if all(getattr(self, k) is None for k in (*TUNE_KEYS, "add_to_guidance")):
            raise ValueError("Change at least one setting or the guidance.")
        return self


def tuned(current: dict, change: TuneChange) -> dict:
    """Tune (desk.standing_tune) after the change: what it sets, and the
    guidance replaced or with one more line."""
    after = {**current}
    for key in TUNE_KEYS:
        if (value := getattr(change, key)) is not None:
            after[key] = value.strip() if key == "guidance" else value
    if change.add_to_guidance is not None:
        line = change.add_to_guidance.strip()
        before = current["guidance"].rstrip()
        after["guidance"] = f"{before}\n{line}" if before else line
    if len(after["guidance"]) > GUIDANCE_LIMIT:
        raise RejectionError(
            "guidance_too_long", "The guidance would be too long.", 422
        )
    if after["min_hours"] >= after["max_hours"]:
        raise RejectionError(
            "invalid_rules", "The minimum must be shorter than the maximum.", 422
        )
    return after


def tune_display(current: dict, change: TuneChange) -> dict:
    """What a Tune card shows: each part it changes, from and to.
    RejectionError when it changes nothing."""
    after = tuned(current, change)
    changes = [
        {"key": k, "from": current[k], "to": after[k]}
        for k in TUNE_KEYS
        if after[k] != current[k]
    ]
    if not changes:
        raise RejectionError("tune_unchanged", "Tune is already set that way.", 409)
    return {"title": "Tune", "artists": [], "reason": change.reason, "changes": changes}


class IncludeInput(ToolInput):
    album_id: UUID | None = Field(
        default=None, description="An album already in the Library."
    )
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=300,
        description="An album the Library lacks, with its artist.",
    )
    artist: str | None = Field(default=None, min_length=1, max_length=300)
    keep: Literal["must_include", "keep_all_week"] = Field(
        description=(
            "must_include: in the next lineup Generate builds, once. "
            "keep_all_week: in every lineup Generate builds for 7 days."
        )
    )
    reason: str = Field(
        min_length=3,
        max_length=200,
        description="What the owner asked for, in a few words.",
    )

    @model_validator(mode="after")
    def one_album(self):
        if (self.album_id is None) == (self.title is None):
            raise ValueError("Give exactly one of album_id or title.")
        if self.title is not None and self.artist is None:
            raise ValueError("Give the artist with the title.")
        return self


class MemoryInput(ToolInput):
    text: str = Field(
        min_length=3,
        max_length=500,
        description="One short fact about the owner's taste, in plain words.",
    )


async def _check_open(session, workspace_id: int, user_id: int) -> None:
    open_proposals = await session.scalar(
        select(func.count())
        .select_from(proposals)
        .where(proposals.c.workspace_id == workspace_id, proposals.c.state == "pending")
    )
    open_memories = await session.scalar(
        select(func.count())
        .select_from(memories)
        .where(memories.c.user_id == user_id, memories.c.state == "proposed")
    )
    if open_proposals + open_memories >= MAX_OPEN:
        raise RejectionError(
            "too_many_open",
            "Ask the owner to apply or dismiss the open proposals first.",
            409,
        )


def _interface(actor: AuthenticatedActor) -> str:
    return actor.interface if actor.interface in ("mcp", "api") else "producer"


async def _store(context: ToolContext, tool: str, args: ToolInput, display: dict):
    async with context.sessions() as session, session.begin():
        workspace = await owned_workspace(
            session, context.actor, context.workspace_uuid, lock=True
        )
        await _check_open(session, workspace["id"], context.actor.user_id)
        row = (
            (
                await session.execute(
                    insert(proposals)
                    .values(
                        workspace_id=workspace["id"],
                        interface=_interface(context.actor),
                        tool=tool,
                        input=args.model_dump(mode="json"),
                        display=display,
                    )
                    .returning(proposals)
                )
            )
            .mappings()
            .one()
        )
    return {
        "proposed": True,
        "proposal_id": str(row["uuid"]),
        "note": "Nothing changed yet. The owner applies or dismisses it in Palinsesto.",
        **_untrusted_display(row),
    }


async def propose_pick(context: ToolContext, args: PickInput) -> dict:
    data = await _desk(context)
    _refuse_kicked(data, args)
    if args.album_id is not None:
        album_id = str(args.album_id)
        if album_id not in data["albums"]:
            raise RejectionError("album_not_found", "No such album.", 404)
        if album_id in {p["album_id"] for p in data["picks"]}:
            raise RejectionError("already_picked", "That album is already a Pick.", 409)
        album = data["albums"][album_id]
        display = {
            "album_id": album_id,
            "title": album["title"],
            "artists": [data["artists"][a]["name"] for a in album["artist_ids"]],
            "year": int(album["released"][:4]),
            "genre": album["genre"],
            "image_url": album["image_url"],
        }
    else:
        remote = await context.spotify.lookup(
            context.actor, context.workspace_uuid, args.spotify_ref
        )
        display = {
            "spotify_ref": remote.ref,
            "title": remote.title,
            "artists": [name for _, name in remote.artists],
            "year": remote.released.year,
            "genre": None,
            "image_url": remote.image_url,
        }
    return await _store(
        context, "propose_pick", args, {**display, "reason": args.reason}
    )


async def propose_feature(context: ToolContext, args: FeatureInput) -> dict:
    data = await _desk(context)
    shown = []
    for choice in args.albums:
        _refuse_kicked(data, choice)
        if choice.album_id is not None:
            album = data["albums"].get(str(choice.album_id))
            if album is None:
                raise RejectionError("album_not_found", "No such album.", 404)
            shown.append(
                {
                    "album_id": str(choice.album_id),
                    "spotify_ref": None,
                    "title": album["title"],
                    "artists": [
                        data["artists"][a]["name"] for a in album["artist_ids"]
                    ],
                    "year": int(album["released"][:4]),
                    "image_url": album["image_url"],
                }
            )
        else:
            remote = await context.spotify.lookup(
                context.actor, context.workspace_uuid, choice.spotify_ref
            )
            shown.append(
                {
                    "album_id": None,
                    "spotify_ref": remote.ref,
                    "title": remote.title,
                    "artists": [name for _, name in remote.artists],
                    "year": remote.released.year,
                    "image_url": remote.image_url,
                }
            )
    keys = [a["album_id"] or a["spotify_ref"] for a in shown]
    if len(set(keys)) != len(keys):
        raise RejectionError(
            "invalid_feature", "Give two or three different albums.", 422
        )
    display = {
        "title": args.title,
        "artists": [],
        "reason": args.reason,
        "albums": shown,
    }
    return await _store(context, "propose_feature", args, display)


async def propose_genre(context: ToolContext, args: GenreInput) -> dict:
    data = await _desk(context)
    album = data["albums"].get(str(args.album_id))
    if album is None:
        raise RejectionError("album_not_found", "No such album.", 404)
    display = {
        "album_id": str(args.album_id),
        "title": album["title"],
        "artists": [data["artists"][a]["name"] for a in album["artist_ids"]],
        "genre": args.genre,
        "reason": f"Genre: {album['genre']} to {args.genre}",
    }
    return await _store(context, "propose_genre", args, display)


async def propose_include(context: ToolContext, args: IncludeInput) -> dict:
    """A Library album, or one found by title and artist (services/finder),
    to mark Must include or Keep all week once the owner applies it."""
    from palinsesto.services import finder

    data = await _desk(context)
    if args.album_id is not None:
        album_id = str(args.album_id)
        album = data["albums"].get(album_id)
        if album is None:
            raise RejectionError("album_not_found", "No such album.", 404)
        shown = {
            "album_id": album_id,
            "title": album["title"],
            "artists": [data["artists"][a]["name"] for a in album["artist_ids"]],
            "year": int(album["released"][:4]),
            "image_url": album["image_url"],
        }
    else:
        async with context.sessions() as session, session.begin():
            workspace = await owned_workspace(
                session, context.actor, context.workspace_uuid
            )
        found = await finder.look_up(
            context.sessions,
            context.sources,
            context.spotify,
            context.actor,
            workspace,
            args.title or "",
            args.artist,
        )
        if found is None:
            raise RejectionError(
                "album_not_found", "Neither MusicBrainz nor Spotify has it.", 404
            )
        shown = found
    held = data["albums"].get(shown["album_id"] or "")
    if held and held["kicked"]:
        raise RejectionError("album_kicked", "The owner kicked that album out.", 409)
    display = {**shown, "keep": args.keep, "reason": args.reason}
    return await _store(context, "propose_include", args, display)


async def propose_tune(context: ToolContext, args: TuneChange) -> dict:
    async with context.sessions() as session, session.begin():
        workspace = await owned_workspace(
            session, context.actor, context.workspace_uuid
        )
        current = await desk.standing_tune(session, workspace["id"])
        display = tune_display(current, args)
    result = await _store(context, "propose_tune", args, display)
    return {**result, "changes": display["changes"]}


async def draft_tune(session, workspace_id: int, user_id: int, change: TuneChange):
    """Store a Tune proposal from the Maestro in Refine, inside the caller's
    transaction; None when it would change nothing or too many wait."""
    try:
        display = tune_display(await desk.standing_tune(session, workspace_id), change)
        await _check_open(session, workspace_id, user_id)
    except RejectionError:
        return None
    return (
        (
            await session.execute(
                insert(proposals)
                .values(
                    workspace_id=workspace_id,
                    interface="producer",
                    tool="propose_tune",
                    input=change.model_dump(mode="json"),
                    display=display,
                )
                .returning(proposals)
            )
        )
        .mappings()
        .one()
    )


async def propose_memory(context: ToolContext, args: MemoryInput) -> dict:
    async with context.sessions() as session, session.begin():
        workspace = await owned_workspace(
            session, context.actor, context.workspace_uuid, lock=True
        )
        await _check_open(session, workspace["id"], context.actor.user_id)
        found = await session.scalar(
            insert(memories)
            .values(
                user_id=context.actor.user_id,
                text=args.text.strip(),
                interface=_interface(context.actor),
            )
            .returning(memories.c.uuid)
        )
    return {
        "proposed": True,
        "memory_id": str(found),
        "note": "Not remembered yet. The owner keeps or dismisses it in Palinsesto.",
    }


TOOLS: tuple[CatalogTool, ...] = (
    CatalogTool(
        "read_session",
        "The open session: its lineup in order, how it checks against the rules, "
        "and the best candidates in each lane (new_release, first_play, "
        "favourite for five-star albums, kept_artist for favourite artists, pick). "
        "asked_back lists the albums the owner asked for again: must_include "
        "goes in the next lineup, keep_all_week in every lineup for 7 days, "
        "play_again_soon should come back soon.",
        NoInput,
        read_session,
    ),
    CatalogTool(
        "search_library",
        "Albums in the owner's Library, by words in the title or artist and by "
        "genre, with the sessions each played in and its stars (1 to 5), or missed "
        "when the owner didn't get to it, and again when the owner asked for it "
        "back (play_again_soon, must_include or keep_all_week).",
        SearchLibraryInput,
        search_library,
    ),
    CatalogTool(
        "read_taste",
        "The owner's Tune (sliders, limits and guidance), the memories they "
        "approved, and "
        "facts computed from the history: five-star albums, favourite artists, "
        "blocked artists, genre mix, and the 12-week stats (stars by lane, how "
        "often each rule held, artists and genres wearing out, five-star albums "
        "due back).",
        NoInput,
        read_taste,
    ),
    CatalogTool(
        "read_history",
        "Sessions in History (closed after a Send), newest first, with each "
        "album's stars (1 to 5) or missed, and its note.",
        HistoryInput,
        read_history,
    ),
    CatalogTool(
        "search_spotify",
        "Albums on Spotify for a query such as 'artist title'. Use it to match "
        "albums named on a web page or list to a spotify_ref.",
        SpotifySearchInput,
        search_spotify,
    ),
    CatalogTool(
        "match_albums",
        "Match albums named on a web page or list (artist and title, up to 25) to "
        "the Library (album_id) or else Spotify (spotify_ref), ready to propose. "
        "An album marked kicked is one the owner kicked out: leave it out.",
        MatchAlbumsInput,
        match_albums,
    ),
    CatalogTool(
        "musicbrainz_album",
        "An album's MusicBrainz release group, with the genres its voters gave "
        "it and the Palinsesto genre they suggest. Takes a Library album_id, or "
        "a title and artist from elsewhere.",
        MusicBrainzAlbumInput,
        musicbrainz_album,
    ),
    CatalogTool(
        "albums_for_genre",
        "Albums MusicBrainz voters tagged with a genre, such as 'dub' or "
        "'ethiopian jazz'. Unranked: weigh them against the owner's taste.",
        GenreAlbumsInput,
        albums_for_genre,
    ),
    CatalogTool(
        "similar_artists",
        "Artists listened to alongside an artist (ListenBrainz), each marked if "
        "it is already in the Library.",
        SimilarArtistsInput,
        similar_artists,
    ),
    CatalogTool(
        "awards",
        "Awards and nominations from Wikidata: who won or was nominated for an "
        "award (optionally in one year), or what a Library album or an artist won.",
        AwardsInput,
        awards,
    ),
    CatalogTool(
        "list_proposals",
        "Proposals and proposed memories still waiting for the owner.",
        NoInput,
        list_proposals,
    ),
    CatalogTool(
        "propose_pick",
        "Propose an album for the Picks lane, from the Library (album_id) or "
        "Spotify (spotify_ref), with a one-sentence sourced reason. The owner "
        "applies or dismisses it.",
        PickInput,
        propose_pick,
        writes=True,
    ),
    CatalogTool(
        "propose_feature",
        "Draft a Feature for the owner to approve: a named block of two or three "
        "albums that play together in the session, such as a label hour, a year, a "
        "city or a producer, with one sourced reason. Nothing changes until the "
        "owner applies it in Palinsesto.",
        FeatureInput,
        propose_feature,
        writes=True,
    ),
    CatalogTool(
        "propose_genre",
        "Propose a genre for an album in the Library. The owner applies it.",
        GenreInput,
        propose_genre,
        writes=True,
    ),
    CatalogTool(
        "propose_include",
        "Propose that an album go in the next lineup Generate builds "
        "(must_include) or in every lineup for the next 7 days "
        "(keep_all_week), such as 'add this album every day this week'. Give a "
        "Library album_id, or a title and artist for an album the Library "
        "lacks: it is found on MusicBrainz, or Spotify when MusicBrainz lacks "
        "it, and added to the Library when the owner applies it.",
        IncludeInput,
        propose_include,
        writes=True,
    ),
    CatalogTool(
        "propose_tune",
        "Propose a change to Tune: its sliders and the guidance, the owner's "
        "standing instructions for every session. Use add_to_guidance for a new "
        "standing wish, such as 'from now on open with a worship album'. Set only "
        "what the owner asked to change. The owner applies it and can undo it.",
        TuneChange,
        propose_tune,
        writes=True,
    ),
    CatalogTool(
        "propose_memory",
        "Propose a short fact about the owner's taste to remember across "
        "conversations. Kept only if the owner approves it.",
        MemoryInput,
        propose_memory,
        writes=True,
    ),
)
CATALOG = {tool.name: tool for tool in TOOLS}
# Old tool name to new. `call` and /mcp answer the old names with the new
# payload; the Maestro and GET /api/tools list only the new ones.
# Remove after 15 January 2027.
RENAMED = {"read_desk": "read_session", "read_log_book": "read_history"}
RENAMED_UNTIL = "15 January 2027"


async def call(context: ToolContext, name: str, arguments: dict) -> dict:
    """Validate and run one catalog tool; RejectionError on refusal."""
    tool = CATALOG.get(RENAMED.get(name, name))
    if tool is None:
        raise RejectionError("unknown_tool", "There is no such tool.", 404)
    from pydantic import ValidationError

    try:
        args = tool.input.model_validate(arguments)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}"
            for e in error.errors(include_url=False, include_input=False)[:6]
        )
        raise RejectionError("invalid_arguments", problems, 422) from None
    return await tool.run(context, args)
