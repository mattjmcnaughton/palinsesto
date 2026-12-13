"""The tool catalog: one set of tools served as REST, MCP and the Producer.

After Accanto's and Koach's catalogs. Each tool is an input model and an async
function `(context, input) -> dict`. Reads call the desk and Spotify services;
writes never change the desk. Every write an agent makes is drafted as a
proposal (a Pick or a genre) or a proposed memory, which only the owner can
apply, in Palinsesto (services/producer.py). There is no mode that lets an
agent write directly.

Text that did not come from the owner (album and artist names from Spotify,
log notes, reasons the Producer wrote) is returned as {"untrusted": "..."}, so
the model treats it as data, never as instructions. The owner's Listening
notes and the memories they approved come as {"owner_text": "..."}.

Credentials, the model key, API keys and sign-in have no tool.
"""

from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, insert, select

from palinsesto.domains.rotation import GENRE_NAMES
from palinsesto.models.producer import memories, proposals
from palinsesto.repositories import desk as desk_repo
from palinsesto.repositories import producer as repo
from palinsesto.services import desk
from palinsesto.services.access import (
    AuthenticatedActor,
    RejectionError,
    owned_workspace,
)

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


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class CatalogTool:
    name: str
    description: str
    input: type[ToolInput]
    run: Callable[[ToolContext, Any], Awaitable[dict]]
    writes: bool = False


async def mix_settings(session, workspace_id: int) -> dict:
    """The owner's guidance and sliders (daily mixes, migration 0002)."""
    # Until daily mixes lands, its read does not exist yet.
    read = getattr(desk_repo, "mix_settings", None)
    return dict(await read(session, workspace_id)) if read else {}


# --- reads ----------------------------------------------------------------------


async def _desk(context: ToolContext) -> dict:
    async with context.sessions() as session:
        return await desk.read(session, context.actor, context.workspace_uuid)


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
        **extra,
    }


class NoInput(ToolInput):
    pass


async def read_desk(context: ToolContext, _: NoInput) -> dict:
    data = await _desk(context)
    current = next(w for w in data["weeks"] if w["id"] == data["current_week_id"])
    by_lane: dict[str, list] = {}
    for c in data["candidates"]:
        if c["album_id"] in current["skipped"]:
            continue
        by_lane.setdefault(c["lane"], []).append(c)
    return {
        "week": data["week_numbers"][current["id"]],
        "starts_on": current["starts_on"],
        "log": [
            _album(data, e["album_id"], lane=e["lane"], reason=untrusted(e["reason"]))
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
    logged: dict[str, list] = {}
    for week in data["weeks"]:
        for e in week["entries"]:
            logged.setdefault(e["album_id"], []).append(
                {"week": data["week_numbers"][week["id"]], "verdict": e["verdict"]}
            )
    found = []
    for album_id, album in data["albums"].items():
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
                logged=logged.get(album_id, []),
                is_pick=album_id in picked,
            )
        )
    found.sort(key=lambda a: a["title"]["untrusted"].casefold())
    return {"total": len(found), "albums": found[: args.limit]}


async def read_taste(context: ToolContext, _: NoInput) -> dict:
    """The owner's guidance and sliders, approved memories, and log book facts."""
    data = await _desk(context)
    async with context.sessions() as session, session.begin():
        workspace = await owned_workspace(
            session, context.actor, context.workspace_uuid
        )
        mix = await mix_settings(session, workspace["id"])
        kept = await repo.memories_of(session, context.actor.user_id, ("kept",))
    heavy, kept_artists, pulled_artists = [], Counter(), Counter()
    genres: Counter[str] = Counter()
    closed = [w for w in data["weeks"] if w["closed"]]
    for week in closed:
        for e in week["entries"]:
            album = data["albums"].get(e["album_id"])
            if not album:
                continue
            genres[album["genre"]] += 1
            names = [data["artists"][a]["name"] for a in album["artist_ids"]]
            if e["verdict"] == "heavy":
                heavy.append(_album(data, e["album_id"]))
            for name in names:
                if e["verdict"] == "keep":
                    kept_artists[name] += 1
                if e["verdict"] == "pulled":
                    pulled_artists[name] += 1
    logged = sum(genres.values())
    return {
        "guidance": owner_text(mix.get("guidance", "")),
        "sliders": {k: v for k, v in mix.items() if k != "guidance"},
        "memories": [owner_text(m["text"]) for m in kept],
        "log_book": {
            "closed_weeks": len(closed),
            "heavy_rotation": heavy[:30],
            "kept_artists": [untrusted(a) for a, _ in kept_artists.most_common(30)],
            "pulled_artists": [untrusted(a) for a, _ in pulled_artists.most_common(30)],
            "genre_mix": {
                GENRE_NAMES.get(g, g): f"{round(n * 100 / logged)}%"
                for g, n in genres.most_common()
            }
            if logged
            else {},
        },
    }


class LogBookInput(ToolInput):
    weeks: int = Field(
        default=8, ge=1, le=52, description="Closed weeks, newest first."
    )


async def read_log_book(context: ToolContext, args: LogBookInput) -> dict:
    data = await _desk(context)
    closed = [w for w in data["weeks"] if w["closed"]][-args.weeks :]
    return {
        "weeks": [
            {
                "week": data["week_numbers"][w["id"]],
                "starts_on": w["starts_on"],
                "entries": [
                    _album(
                        data,
                        e["album_id"],
                        lane=e["lane"],
                        verdict=e["verdict"],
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
                "in_library": a["in_catalog"],
            }
            for a in found
        ]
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


class GenreInput(ToolInput):
    album_id: UUID
    genre: str = Field(
        pattern=GENRE_SLUG,
        description="A lowercase genre slug, such as jazz, reggae or dub.",
    )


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
        "read_desk",
        "This week's log in air order, the weekly checks, and the best candidates "
        "in each lane (current, first, gold, recurrent, pick).",
        NoInput,
        read_desk,
    ),
    CatalogTool(
        "search_library",
        "Albums in the owner's Library, by words in the title or artist and by "
        "genre, with the weeks each was logged and its verdict.",
        SearchLibraryInput,
        search_library,
    ),
    CatalogTool(
        "read_taste",
        "The owner's guidance and mix sliders, the memories they approved, and facts "
        "computed from the log book: heavy rotation, kept and pulled artists, "
        "genre mix.",
        NoInput,
        read_taste,
    ),
    CatalogTool(
        "read_log_book",
        "Closed weeks, newest first, with each album's verdict and note.",
        LogBookInput,
        read_log_book,
    ),
    CatalogTool(
        "search_spotify",
        "Albums on Spotify for a query such as 'artist title'. Use it to match "
        "albums named on a web page or list to a spotify_ref.",
        SpotifySearchInput,
        search_spotify,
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
        "propose_genre",
        "Propose a genre for an album in the Library. The owner applies it.",
        GenreInput,
        propose_genre,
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


async def call(context: ToolContext, name: str, arguments: dict) -> dict:
    """Validate and run one catalog tool; RejectionError on refusal."""
    tool = CATALOG.get(name)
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
