"""The desk: the Library, spin sessions, entries, stars and rules of one Workspace.

Every write locks the Workspace row, applies one change, and returns the whole
desk again, so the browser never reconciles partial state.
"""

import asyncio
from dataclasses import asdict, fields
from datetime import UTC, date, datetime, time, timedelta
from typing import NoReturn
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    Integer,
    and_,
    column,
    delete,
    func,
    insert,
    or_,
    select,
    update,
    values,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert

from palinsesto.config import settings
from palinsesto.domains import candidates as r
from palinsesto.domains import features as f
from palinsesto.domains import generate as g
from palinsesto.domains import order as ordering
from palinsesto.domains import picks as p
from palinsesto.domains import schedules as cadence
from palinsesto.domains import stats
from palinsesto.domains.playlist import Slot, description, session_cover
from palinsesto.domains.playlist_names import playlist_name, session_template
from palinsesto.domains.trails import KIND as TRAILS_KIND
from palinsesto.models.accounts import workspaces
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.maestro import picks, proposals
from palinsesto.models.schedules import schedules
from palinsesto.models.spin_sessions import (
    spin_entries,
    spin_sessions,
    upcoming_sessions,
)
from palinsesto.repositories import desk as repo
from palinsesto.repositories import jobs
from palinsesto.repositories import maestro as maestro_repo
from palinsesto.services import profile as public_profile
from palinsesto.services.access import (
    AuthenticatedActor,
    RejectionError,
    owned_workspace,
)
from palinsesto.services.sources import TAG_KIND
from palinsesto.services.spotify import SYNC_KIND, UnfinishedSendError, needs_reconnect

# The `workspace.policy` column keeps the keys it was first written with. This
# is the one place they meet the names the rest of the code and the API use.
STORED_RULE_KEYS = {
    "min_new_releases": "min_currents",
    "min_favourites": "min_gold",
    "favourite_cooldown_weeks": "gold_cooldown_weeks",
    "new_release_window_days": "current_window_days",
}


def rules_of(stored: dict) -> r.Rules:
    """The rules read from the `workspace.policy` column."""
    named = {
        f.name: stored[key]
        for f in fields(r.Rules)
        if (key := STORED_RULE_KEYS.get(f.name, f.name)) in stored
    }
    return r.Rules(**named)


def stored_rules(rules: r.Rules) -> dict:
    """The rules as the `workspace.policy` column stores them."""
    return {STORED_RULE_KEYS.get(k, k): v for k, v in asdict(rules).items()}


def domain(data: dict, rules: r.Rules) -> r.Desk:
    return r.Desk(
        artists={k: v["name"] for k, v in data["artists"].items()},
        albums={
            k: r.Album(
                k,
                a["title"],
                tuple(a["artist_ids"]),
                date.fromisoformat(a["released"]),
                a["seconds"],
                a["genre"],
                bool(a["kicked"]),
                a.get("again"),
            )
            for k, a in data["albums"].items()
        },
        sessions=tuple(
            r.SpinSession(
                w["id"],
                date.fromisoformat(w["starts_on"]),
                tuple(
                    r.Entry(
                        e["album_id"], e["lane"], e["reason"], e["stars"], e["missed"]
                    )
                    for e in w["entries"]
                ),
                w["closed"],
                w["name"],
            )
            # A session closed unsent never played, so lanes, Stats, Trails
            # and Picks never see it.
            for w in data["spin_sessions"]
            if g.heard(w)
        ),
        rules=rules,
        marks={
            k: r.ArtistMark(v["mark"], date.fromisoformat(v["marked_on"]))
            for k, v in data["artists"].items()
            if v["mark"]
        },
    )


def today_of(workspace) -> date:
    return repo.today_in(workspace["time_zone"], datetime.now(UTC))


async def next_day(session, workspace, after: date | None) -> date:
    """The day a new session plays: the first day of the New session schedule
    from today on, after the session before it; today with no schedule."""
    start = today_of(workspace)
    if after is not None:
        start = max(start, date.fromordinal(after.toordinal() + 1))
    weekdays = await session.scalar(
        select(schedules.c.weekdays).where(
            schedules.c.workspace_id == workspace["id"],
            schedules.c.kind == cadence.NEW_SESSION,
            schedules.c.enabled,
        )
    )
    return cadence.next_day(weekdays or 0, start)


async def take_upcoming(session, workspace_id: int, day: date) -> dict:
    """The brief and Tune written ahead for `day`, as values for the session
    that opens on it, or nothing. Its upcoming session goes, and any for an
    earlier day, which no session will open on now."""
    taken = await repo.rows(
        session,
        delete(upcoming_sessions)
        .where(
            upcoming_sessions.c.workspace_id == workspace_id,
            upcoming_sessions.c.starts_on <= day,
        )
        .returning(
            upcoming_sessions.c.starts_on,
            upcoming_sessions.c.brief,
            upcoming_sessions.c.tune,
        ),
    )
    found = next((u for u in taken if u["starts_on"] == day), None)
    return {"brief": found["brief"], "tune": found["tune"]} if found else {}


async def open_on(session, workspace, day: date) -> None:
    """Open the session for `day`, with what was written ahead for it."""
    await session.execute(
        insert(spin_sessions).values(
            workspace_id=workspace["id"],
            starts_on=day,
            **await take_upcoming(session, workspace["id"], day),
        )
    )


async def ensure_open_session(session, workspace) -> None:
    """A Workspace always has one open session, today's at first."""
    if await repo.open_session(session, workspace["id"]):
        return
    last = await session.scalar(
        select(func.max(spin_sessions.c.starts_on)).where(
            spin_sessions.c.workspace_id == workspace["id"]
        )
    )
    await open_on(session, workspace, await next_day(session, workspace, last))


def picks_of(data: dict) -> list[p.Pick]:
    return [
        p.Pick(x["album_id"], x["reason"], date.fromisoformat(x["picked_on"]))
        for x in data["picks"]
    ]


def order_checks_of(desk: r.Desk, album_ids) -> list[dict]:
    """The order checks for one order, given as album IDs."""
    order = [desk.albums[i] for i in album_ids if i in desk.albums]
    return [asdict(c) for c in ordering.checks(order)]


def view(data: dict, rules: r.Rules) -> dict:
    """The desk as the browser reads it: records plus what the engine derives."""
    desk = domain(data, rules)
    current = desk.current
    connection = data.pop("connection")
    on_desk = data["spin_sessions"][-1]
    return {
        **data,
        "order_checks": order_checks_of(
            desk, [e["album_id"] for e in on_desk["entries"]]
        ),
        "rules": asdict(rules),
        "open_spin_session_id": current.id,
        "candidates": [asdict(c) for c in p.candidates(desk, picks_of(data))],
        "checks": [asdict(c) for c in r.checks(desk, current)],
        "stats": asdict(stats.stats(desk)),
        "spotify": public_connection(connection),
        "sync": public_sync(data.pop("sync", None)),
        "tagging": public_sync(data.pop("tagging", None)),
        "trails": public_sync(data.pop("trails", None)),
    }


def proposal_view(row) -> dict:
    shown = row["display"]
    return {
        "id": str(row["uuid"]),
        "tool": row["tool"],
        "state": row["state"],
        "interface": row["interface"],
        "error": row["error"],
        "created_at": row["created_at"].isoformat(),
        **{
            k: shown.get(k)
            for k in (
                "album_id",
                "spotify_ref",
                "title",
                "artists",
                "year",
                "genre",
                "image_url",
                "reason",
                "trail",
                "albums",
                "changes",
                "keep",
            )
        },
    }


def public_connection(row) -> dict:
    """Connection status for the browser. Secrets never leave the server."""
    if row is None:
        return {"state": "not_set_up"}
    return {
        "state": row["state"],
        "client_id": row["client_id"],
        "error": row["error"],
        "account_name": row["account_name"],
        "connected_at": row["connected_at"] and row["connected_at"].isoformat(),
        "synced_at": row["synced_at"] and row["synced_at"].isoformat(),
        "needs_reconnect": row["state"] == "connected" and needs_reconnect(row),
    }


def public_sync(run) -> dict | None:
    """The latest run of a job: state, counts and a safe error code."""
    if run is None:
        return None
    return {
        "id": str(run["uuid"]),
        "state": run["state"],
        "steps": run["steps"],
        "counts": run["counts"],
        "error_code": run["error_code"],
        "phase": run["phase"],
        "not_before": run["not_before"] and run["not_before"].isoformat(),
        "created_at": run["created_at"].isoformat(),
        "updated_at": run["updated_at"].isoformat(),
        "finished_at": run["finished_at"] and run["finished_at"].isoformat(),
    }


async def load(session, workspace_id: int) -> dict:
    """The desk's records, the latest job runs, the Picks and pending Picks."""
    data = await repo.load(session, workspace_id)
    runs = await jobs.latest_each(
        session,
        workspace_id,
        (SYNC_KIND, TAG_KIND, TRAILS_KIND),
        stale_after=settings.job_stale_after,
    )
    data["sync"], data["tagging"] = runs.get(SYNC_KIND), runs.get(TAG_KIND)
    data["trails"] = runs.get(TRAILS_KIND)
    data["picks"] = await maestro_repo.picks_of(session, workspace_id)
    data["up_next"] = up_next_of(data)
    # Drafted Picks and Features from any agent or Trails, in the Picks lane.
    data["proposals"] = [
        proposal_view(row)
        for row in await maestro_repo.proposals_of(
            session, workspace_id, tools=("propose_pick", "propose_feature")
        )
    ]
    return data


def up_next_of(data: dict) -> list[str]:
    """Up next, oldest first: albums marked Must include or Keep all week,
    then Picks marked for the next lineup whose album is held and on no
    lineup yet. Removed
    from a lineup before it plays, an album comes back. Missed albums don't
    go Up next: a whole missed session would fill the next lineup. A session
    closed unsent never played, so its albums come back too."""
    placed = {
        e["album_id"] for s in data["spin_sessions"] if g.heard(s) for e in s["entries"]
    }
    blocked = {k for k, a in data["artists"].items() if a["mark"] == "blocked"}
    picked = [
        x["album_id"]
        for x in reversed(data["picks"])
        if x["up_next"] and x["album_id"] not in placed
    ]
    current = data["spin_sessions"][-1]
    lineup = {e["album_id"] for e in current["entries"]}
    must = sorted(
        (
            k
            for k, a in data["albums"].items()
            if g.must(a, current["starts_on"]) and k not in lineup
        ),
        key=lambda k: data["albums"][k]["again_on"] or "",
    )
    return [
        k
        for k in dict.fromkeys(must + picked)
        if k in data["albums"]
        and not data["albums"][k]["kicked"]
        and not blocked & set(data["albums"][k]["artist_ids"])
    ]


# Workspaces with a Send under way in this process, so a screen that comes
# back mid-Send, or another device, shows it until Spotify answers.
SENDING: set[UUID] = set()


async def read(session, actor: AuthenticatedActor, workspace_uuid: UUID) -> dict:
    async with session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
        await ensure_open_session(session, workspace)
        data = await load(session, workspace["id"])
    public_profile.publish(workspace["uuid"], data, today_of(workspace))
    return {
        **view(data, rules_of(workspace["policy"])),
        "sending": workspace_uuid in SENDING,
    }


async def job_runs(session, actor: AuthenticatedActor, workspace_uuid: UUID) -> dict:
    """The latest sync, tagging and Trails runs: the desk's progress, read alone."""
    async with session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid)
        runs = await jobs.latest_each(
            session,
            workspace["id"],
            (SYNC_KIND, TAG_KIND, TRAILS_KIND),
            stale_after=settings.job_stale_after,
        )
    return {
        "sync": public_sync(runs.get(SYNC_KIND)),
        "tagging": public_sync(runs.get(TAG_KIND)),
        "trails": public_sync(runs.get(TRAILS_KIND)),
        "sending": workspace_uuid in SENDING,
    }


async def write(session, actor, workspace_uuid, change) -> dict:
    """Run one change under the Workspace lock, then return the new desk.

    A change that leaves the rules alone and already holds the new desk's
    records returns them, so they aren't read again; any other returns None."""
    async with session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
        await ensure_open_session(session, workspace)
        data = await change(session, workspace)
        stored = workspace["policy"]
        if data is None:
            # The lock still holds, so only the rules can have changed.
            stored = await session.scalar(
                select(workspaces.c.policy).where(workspaces.c.id == workspace["id"])
            )
            data = await load(session, workspace["id"])
    # Committed: the public page follows, while the database is awake.
    public_profile.publish(workspace["uuid"], data, today_of(workspace))
    return {**view(data, rules_of(stored)), "sending": workspace_uuid in SENDING}


def not_found(what: str):
    return RejectionError(f"{what}_not_found", f"No such {what}.", 404)


async def album_or_404(session, workspace_id, album_uuid) -> int:
    found = await repo.album_id(session, workspace_id, album_uuid)
    if found is None:
        raise not_found("album")
    return found


async def session_or_404(session, workspace_id, session_uuid):
    row = (
        (
            await session.execute(
                select(spin_sessions).where(
                    spin_sessions.c.workspace_id == workspace_id,
                    spin_sessions.c.uuid == session_uuid,
                )
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise not_found("session")
    return row


async def unlocked(session, workspace_id):
    """The open session, while its lineup can still change."""
    found = await repo.open_session(session, workspace_id)
    if found["finalized_at"] is not None:
        raise RejectionError("finalized", "Reopen the session to change it.", 409)
    return found


async def entries_of(session, session_id):
    return await repo.rows(
        session,
        select(spin_entries)
        .where(spin_entries.c.session_id == session_id)
        .order_by(spin_entries.c.position),
    )


async def renumber(
    session, ordered_ids: list[int], pinned: set[int] | None = None
) -> None:
    """Number the entries in order with one statement, at any length, and pin
    exactly the entries in `pinned` when it is given."""
    if not ordered_ids:
        return
    order = values(
        column("id", BigInteger),
        column("position", Integer),
        column("pinned", Boolean),
        name="ordered",
    ).data(
        [
            (entry_id, position, bool(pinned and entry_id in pinned))
            for position, entry_id in enumerate(ordered_ids)
        ]
    )
    changes = {"position": order.c.position}
    if pinned is not None:
        changes["pinned"] = order.c.pinned
    await session.execute(
        update(spin_entries).where(spin_entries.c.id == order.c.id).values(changes)
    )


# Changes. Each takes (session, workspace) once bound to its arguments.


async def send(session, actor, workspace_uuid, spotify):
    SENDING.add(workspace_uuid)
    try:
        await _send(session, actor, workspace_uuid, spotify)
    finally:
        SENDING.discard(workspace_uuid)


async def _send(session, actor, workspace_uuid, spotify):
    # Albums found on MusicBrainz get their Spotify link first, if they can.
    await spotify.link_lineup(actor, workspace_uuid)
    try:
        async with session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)

            async def to_spotify(*args):
                return await spotify.send(actor, workspace_uuid, *args)

            await deliver(session, workspace, to_spotify)
    except UnfinishedSendError as unfinished:
        await keep_playlist(session, workspace["id"], unfinished)


async def keep_playlist(
    session, workspace_id: int, unfinished: UnfinishedSendError
) -> NoReturn:
    """After a Send failed past creating its playlist and its transaction rolled
    back, keep that playlist on the open session so the next Send fills it,
    leaving `sent` as it was. Then raise the Send's error."""
    async with session.begin():
        await session.execute(
            update(spin_sessions)
            .where(
                spin_sessions.c.workspace_id == workspace_id,
                spin_sessions.c.closed_at.is_(None),
            )
            .values(playlist_ref=unfinished.playlist)
        )
    raise unfinished.error from None


async def deliver(session, workspace, send) -> int:
    """Finalize the open session and send it with
    `send(name, description, cover, refs, previous)`, then record it. Caller owns
    the transaction. Returns the track count."""
    # Serialize resends without blocking the whole Workspace.
    on_desk = (
        (
            await session.execute(
                select(spin_sessions)
                .where(
                    spin_sessions.c.workspace_id == workspace["id"],
                    spin_sessions.c.closed_at.is_(None),
                )
                .with_for_update()
            )
        )
        .mappings()
        .first()
    )
    entries = await entries_of(session, on_desk["id"]) if on_desk else []
    if not entries:
        raise RejectionError("empty_session", "Add an album first.", 409)
    ids = [e["album_id"] for e in entries]
    linked = {
        r["id"]: r
        for r in (
            await session.execute(
                select(
                    albums.c.id,
                    albums.c.uuid,
                    albums.c.title,
                    albums.c.genre,
                    albums.c.seconds,
                    service_links.c.ref,
                )
                .join(service_links, service_links.c.album_id == albums.c.id)
                .where(albums.c.id.in_(ids), service_links.c.service == "spotify")
            )
        ).mappings()
    }
    if not linked:
        raise RejectionError(
            "missing_link", "No album in the lineup is on Spotify yet.", 409
        )
    # Albums Spotify hasn't linked yet, such as one found on MusicBrainz that
    # its search missed, stay in the lineup; the playlist leaves them out and
    # `sent` names them, so a later Send again picks them up once linked.
    missing = [i for i in ids if i not in linked]
    uuid_of = dict(
        (
            await session.execute(
                select(albums.c.id, albums.c.uuid).where(albums.c.id.in_(missing))
            )
        ).all()
    )
    left_out = [str(uuid_of[i]) for i in missing]
    ids = [i for i in ids if i in linked]
    entries = [e for e in entries if e["album_id"] in linked]
    credited: dict[int, list[str]] = {}
    for album_id, name in await session.execute(
        select(album_artists.c.album_id, artists.c.name)
        .join(artists, artists.c.id == album_artists.c.artist_id)
        .where(album_artists.c.album_id.in_(ids))
        .order_by(album_artists.c.position)
    ):
        credited.setdefault(album_id, []).append(name)
    slots = [
        Slot(
            linked[e["album_id"]]["title"],
            ", ".join(credited.get(e["album_id"], [])),
            linked[e["album_id"]]["genre"],
            linked[e["album_id"]]["seconds"],
            e["lane"],
        )
        for e in entries
    ]
    day, name = on_desk["starts_on"], on_desk["name"]
    tune, stored, *_ = await repo.settings(session, workspace["id"])
    cover = await asyncio.to_thread(session_cover, day, slots, tune["hours"], name)
    # Sessions sent before playlist_ref existed keep theirs only in `sent`.
    previous = on_desk["playlist_ref"] or (on_desk["sent"] or {}).get("playlist_ref")
    called = playlist_name(session_template(stored), day)
    playlist, tracks = await send(
        called,
        description(day, slots, on_desk["brief"], name),
        cover,
        [linked[i]["ref"] for i in ids],
        previous,
    )
    now = datetime.now(UTC)
    await session.execute(
        update(spin_sessions)
        .where(spin_sessions.c.id == on_desk["id"])
        .values(
            finalized_at=on_desk["finalized_at"] or now,
            playlist_ref=playlist,
            sent={
                "at": now.isoformat(),
                "service": "spotify",
                "playlist_ref": playlist,
                "name": called,
                "album_ids": [str(linked[i]["uuid"]) for i in ids],
                "tracks": tracks,
                "left_out": len(left_out),
                "left_out_ids": left_out,
            },
        )
    )
    return tracks


def _check_rules(rules: r.Rules) -> None:
    if rules.min_hours >= rules.max_hours:
        raise RejectionError(
            "invalid_rules", "The minimum must be shorter than the maximum.", 422
        )


def save_tune(settings: dict, rules: r.Rules | None = None):
    """Save Tune: its sliders and guidance, and its limits when given."""

    async def change(session, workspace):
        values: dict = {"mix_settings": settings}
        if rules is not None:
            _check_rules(rules)
            values["policy"] = stored_rules(rules)
        await session.execute(
            update(workspaces).where(workspaces.c.id == workspace["id"]).values(values)
        )

    return change


# Tune's limits as agents name them, each to its Rules field; the share is a
# percent for agents and a fraction in Rules.
LIMITS = {
    "min_hours": "min_hours",
    "max_hours": "max_hours",
    "min_new_releases": "min_new_releases",
    "min_first_plays": "min_first_plays",
    "min_five_star_albums": "min_favourites",
    "max_genre_share": "max_genre_share",
    "no_repeat_artist": "no_repeat_artist",
    "five_star_cooldown_weeks": "favourite_cooldown_weeks",
    "new_release_window_days": "new_release_window_days",
}
SLIDERS = ("discovery", "era", "variety", "album_length", "track_length", "hours")


async def standing_tune(session, workspace_id: int) -> dict:
    """The Workspace's own Tune in one flat dict: sliders, guidance and
    limits, as agents and Tune cards name them. A session's own sliders, if
    any, are not in it."""
    stored, policy = (
        await session.execute(
            select(workspaces.c.mix_settings, workspaces.c.policy).where(
                workspaces.c.id == workspace_id
            )
        )
    ).one()
    rules = rules_of(policy)
    flat = dict(repo.tune_of(stored, policy))
    for name, field in LIMITS.items():
        flat[name] = getattr(rules, field)
    flat["max_genre_share"] = round(rules.max_genre_share * 100)
    return flat


async def save_standing_tune(session, workspace_id: int, flat: dict) -> None:
    """Write a flat Tune from standing_tune back to its two columns."""
    rules = r.Rules(
        **{
            field: flat[name] / 100 if name == "max_genre_share" else flat[name]
            for name, field in LIMITS.items()
        }
    )
    settings = {k: flat[k] for k in (*SLIDERS, "guidance")}
    await save_tune(settings, rules)(session, {"id": workspace_id})


def save_playlist_names(templates: dict):
    """Save the session template, keeping older ones that sync still skips."""

    async def change(session, workspace):
        stored = await repo.playlist_names(session, workspace["id"])
        await session.execute(
            update(workspaces)
            .where(workspaces.c.id == workspace["id"])
            .values(playlist_names={**stored, **templates})
        )

    return change


def save_public_profile(setting: dict):
    """Save the public profile; an address another Workspace's page is on at
    is refused."""

    async def change(session, workspace):
        if setting["on"]:
            taken = await session.scalar(
                select(workspaces.c.id).where(
                    workspaces.c.id != workspace["id"],
                    workspaces.c.public_profile["on"].as_boolean(),
                    workspaces.c.public_profile["handle"].astext == setting["handle"],
                )
            )
            if taken:
                raise RejectionError(
                    "handle_taken", "That address is taken. Try another.", 409
                )
        await session.execute(
            update(workspaces)
            .where(workspaces.c.id == workspace["id"])
            .values(public_profile=setting)
        )

    return change


def pinned_entries(on_desk, entries, album_ids, pins) -> set[int]:
    """The IDs of the entries to pin, marked on `entries` too, for renumber.
    `pins` None keeps the pins of the albums that stay, a stored opener or
    closer included; callers clear those columns from before row pins."""
    legacy = {on_desk["opener_album_id"], on_desk["closer_album_id"]}
    if pins is None:
        pins = {
            a
            for a, e in zip(album_ids, entries, strict=True)
            if e["pinned"] or a in legacy
        }
    elif not pins <= set(album_ids):
        raise RejectionError("invalid_pins", "Pin albums from the lineup.", 422)
    ids = {e["id"] for a, e in zip(album_ids, entries, strict=True) if a in pins}
    for e in entries:
        e["pinned"] = e["id"] in ids
    return ids


async def put_lineup(
    session, workspace, album_ids: list[UUID], pins, data: dict | None = None
) -> dict:
    """Make the session's lineup these albums in this order, with these pinned
    (None keeps the pins of albums that stay). Albums already on it keep their
    lane, reason and Feature; new ones get theirs from the engine.

    `data` is the desk's records read in this transaction before the change, if
    the caller has them. Returns them with the new lineup."""
    on_desk = await unlocked(session, workspace["id"])
    found = dict(
        (
            await session.execute(
                select(albums.c.uuid, albums.c.id).where(
                    albums.c.workspace_id == workspace["id"],
                    albums.c.uuid.in_(album_ids),
                )
            )
        ).all()
    )
    if len(set(album_ids)) != len(album_ids) or len(found) != len(album_ids):
        raise RejectionError(
            "invalid_lineup", "Choose distinct albums from your Library.", 422
        )
    entries = await entries_of(session, on_desk["id"])
    if data is None:
        data = await load(session, workspace["id"])
    kept = {e["album_id"]: dict(e) for e in entries}
    gone = [e["id"] for e in entries if e["album_id"] not in found.values()]
    if gone:
        await session.execute(delete(spin_entries).where(spin_entries.c.id.in_(gone)))
    new = [a for a in album_ids if found[a] not in kept]
    if new:
        desk = domain(data, rules_of(workspace["policy"]))
        chosen = picks_of(data)
        # Past every stored position, so no two entries share one before renumber.
        start = max((e["position"] for e in entries), default=-1) + 1
        rows = []
        for i, album_uuid in enumerate(new):
            entry = p.entry_for(desk, chosen, str(album_uuid))
            rows.append(
                {
                    "session_id": on_desk["id"],
                    "album_id": found[album_uuid],
                    "position": start + i,
                    "lane": entry.lane,
                    "reason": entry.reason,
                }
            )
        added = await repo.rows(
            session, insert(spin_entries).values(rows).returning(spin_entries)
        )
        kept.update({e["album_id"]: dict(e) for e in added})
    left = [kept[found[a]] for a in album_ids]
    alone = await dissolve(session, left)
    for e in left:
        if e["id"] in alone:
            e["feature"] = None
    by_id = {e["id"]: e for e in left}
    order = f.keep_blocks(
        [e["id"] for e in left], {e["id"]: e["feature"] for e in left}
    )
    await renumber(session, order, pinned_entries(on_desk, left, album_ids, pins))
    updated = (
        (
            await session.execute(
                update(spin_sessions)
                .where(spin_sessions.c.id == on_desk["id"])
                .values(
                    skipped=[s for s in on_desk["skipped"] if s not in album_ids],
                    opener_album_id=None,
                    closer_album_id=None,
                )
                .returning(spin_sessions)
            )
        )
        .mappings()
        .one()
    )
    album_uuid = {found[a]: str(a) for a in album_ids}
    data["spin_sessions"][-1] = repo.session_of(
        updated, [by_id[i] for i in order], album_uuid
    )
    data["up_next"] = up_next_of(data)
    return data


def set_lineup(album_ids: list[UUID], pins: set[UUID] | None = None):
    """Replace the lineup, from Refine, undo or the Library; `pins` sets the
    pinned albums, None keeps the pins of albums that stay."""

    async def change(session, workspace):
        return await put_lineup(session, workspace, album_ids, pins)

    return change


async def fill(
    session, workspace, rng=None, data: dict | None = None, again=False
) -> dict:
    """Generate: the lineup filled to Tune's target length with its settings.
    `data` is the desk's records read under this lock, if the caller has them.
    `again`, for the button: a lineup already at its length is generated
    anew around its pins (domains/generate.again). Returns the records with
    the new lineup."""
    if data is None:
        data = await load(session, workspace["id"])
    view = g.again(data) if again else data
    ids = [UUID(i) for i in g.keep_places(data, g.fill(view, data["tune"], rng))]
    return await put_lineup(session, workspace, ids, None, data)


def set_order(album_ids: list[UUID], pins: set[UUID] | None):
    """Put the lineup in this order, with these albums pinned (None keeps
    the pins)."""

    async def change(session, workspace):
        on_desk = await unlocked(session, workspace["id"])
        entries = await repo.rows(
            session,
            select(
                spin_entries.c.id,
                spin_entries.c.feature,
                spin_entries.c.pinned,
                albums.c.uuid,
            )
            .join(albums, albums.c.id == spin_entries.c.album_id)
            .where(spin_entries.c.session_id == on_desk["id"]),
        )
        by_album = {e["uuid"]: e["id"] for e in entries}
        row = {e["uuid"]: dict(e) for e in entries}
        if len(album_ids) != len(by_album) or set(album_ids) != set(by_album):
            raise RejectionError(
                "stale_order", "The lineup changed. Sequence it again.", 409
            )
        # A Feature's albums stay together where its first one lands.
        feature = {e["id"]: e["feature"] for e in entries}
        pinned = pinned_entries(on_desk, [row[a] for a in album_ids], album_ids, pins)
        await renumber(
            session, f.keep_blocks([by_album[a] for a in album_ids], feature), pinned
        )
        await session.execute(
            update(spin_sessions)
            .where(spin_sessions.c.id == on_desk["id"])
            .values(opener_album_id=None, closer_album_id=None)
        )

    return change


def add_entry(album_uuid: UUID):
    """Add an album to the lineup; its lane and reason come from the engine."""

    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        on_desk = await unlocked(session, workspace["id"])
        existing = await entries_of(session, on_desk["id"])
        if any(e["album_id"] == album for e in existing):
            return
        data = await load(session, workspace["id"])
        desk = domain(data, rules_of(workspace["policy"]))
        entry = p.entry_for(desk, picks_of(data), str(album_uuid))
        await session.execute(
            insert(spin_entries).values(
                session_id=on_desk["id"],
                album_id=album,
                position=len(existing),
                lane=entry.lane,
                reason=entry.reason,
            )
        )
        await session.execute(
            update(spin_sessions)
            .where(spin_sessions.c.id == on_desk["id"])
            .values(skipped=[s for s in on_desk["skipped"] if s != album_uuid])
        )

    return change


def remove_entry(album_uuid: UUID):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        on_desk = await unlocked(session, workspace["id"])
        await session.execute(
            delete(spin_entries).where(
                spin_entries.c.session_id == on_desk["id"],
                spin_entries.c.album_id == album,
            )
        )
        # A removed album is no longer pinned by a stored opener or closer.
        for slot in ("opener_album_id", "closer_album_id"):
            if on_desk[slot] == album_uuid:
                await session.execute(
                    update(spin_sessions)
                    .where(spin_sessions.c.id == on_desk["id"])
                    .values({slot: None})
                )
        left = await entries_of(session, on_desk["id"])
        await dissolve(session, left)
        await renumber(session, [e["id"] for e in left])

    return change


async def dissolve(session, entries) -> set[int]:
    """Clear the title of a Feature left with fewer than two albums. Returns
    the entries cleared."""
    alone = set(f.orphans({e["id"]: e["feature"] for e in entries}))
    if alone:
        await session.execute(
            update(spin_entries)
            .where(spin_entries.c.id.in_(alone))
            .values(feature=None)
        )
    return alone


def move_entry(album_uuid: UUID, to: int):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        on_desk = await unlocked(session, workspace["id"])
        entries = await entries_of(session, on_desk["id"])
        moving = next((e["id"] for e in entries if e["album_id"] == album), None)
        if moving is None:
            raise not_found("entry")
        feature = {e["id"]: e["feature"] for e in entries}
        await renumber(session, f.move([e["id"] for e in entries], feature, moving, to))

    return change


def add_feature(title: str, album_uuids: list[UUID], reason: str):
    """Make a Feature on the session: its albums join the lineup (at the end,
    unless some are there already) and play together under one title."""

    async def change(session, workspace):
        if not f.MIN <= len(set(album_uuids)) <= f.MAX:
            raise RejectionError(
                "invalid_feature", "A Feature has two or three albums.", 422
            )
        ids = [await album_or_404(session, workspace["id"], a) for a in album_uuids]
        on_desk = await unlocked(session, workspace["id"])
        entries = await entries_of(session, on_desk["id"])
        taken = {e["feature"] for e in entries if e["feature"]}
        if title in taken:
            raise RejectionError(
                "feature_exists", "This session has a Feature by that name.", 409
            )
        if any(e["album_id"] in ids and e["feature"] for e in entries):
            raise RejectionError(
                "in_feature", "One of these albums is already in a Feature.", 409
            )
        data = await load(session, workspace["id"])
        desk = domain(data, rules_of(workspace["policy"]))
        on_lineup = {e["album_id"] for e in entries}
        for position, (album, album_uuid) in enumerate(
            zip(ids, album_uuids, strict=True), start=len(entries)
        ):
            if album in on_lineup:
                continue
            entry = p.entry_for(desk, picks_of(data), str(album_uuid))
            if entry.lane == "manual":
                entry = r.Entry(entry.album_id, "pick", reason)
            await session.execute(
                insert(spin_entries).values(
                    session_id=on_desk["id"],
                    album_id=album,
                    position=position,
                    lane=entry.lane,
                    reason=entry.reason,
                    feature=title,
                )
            )
        await session.execute(
            update(spin_entries)
            .where(
                spin_entries.c.session_id == on_desk["id"],
                spin_entries.c.album_id.in_(ids),
            )
            .values(feature=title)
        )
        now = await entries_of(session, on_desk["id"])
        await renumber(
            session,
            f.keep_blocks([e["id"] for e in now], {e["id"]: e["feature"] for e in now}),
        )

    return change


def clear_feature(title: str):
    """Break a Feature up: its albums stay on the lineup, no longer a block."""

    async def change(session, workspace):
        on_desk = await unlocked(session, workspace["id"])
        await session.execute(
            update(spin_entries)
            .where(
                spin_entries.c.session_id == on_desk["id"],
                spin_entries.c.feature == title,
            )
            .values(feature=None)
        )

    return change


def skip(album_uuid: UUID | None):
    """Skip an album for this session, or bring every skipped album back (None)."""

    async def change(session, workspace):
        on_desk = await repo.open_session(session, workspace["id"])
        if album_uuid is None:
            skipped = []
        else:
            await album_or_404(session, workspace["id"], album_uuid)
            skipped = list(dict.fromkeys([*on_desk["skipped"], album_uuid]))
        await session.execute(
            update(spin_sessions)
            .where(spin_sessions.c.id == on_desk["id"])
            .values(skipped=skipped)
        )

    return change


def set_brief(brief: str):
    """Set the session's brief: one line of mood the Maestro reads."""

    async def change(session, workspace):
        on_desk = await repo.open_session(session, workspace["id"])
        await session.execute(
            update(spin_sessions)
            .where(spin_sessions.c.id == on_desk["id"])
            .values(brief=brief)
        )

    return change


def set_day_tune(tune: dict | None):
    """Give the open session its own Tune sliders, or None for the Workspace's."""

    async def change(session, workspace):
        await session.execute(
            update(spin_sessions)
            .where(
                spin_sessions.c.workspace_id == workspace["id"],
                spin_sessions.c.closed_at.is_(None),
            )
            .values(tune=tune)
        )

    return change


# How far ahead an upcoming session can be written.
UPCOMING_DAYS = 60


def plan_upcoming(day: date, plan: dict):
    """Write the brief or Tune (`plan` holds either or both; a None Tune is
    the Workspace's) of the upcoming session on `day`, a day after the open
    session's. One left with neither is gone."""

    async def change(session, workspace):
        on_desk = await repo.open_session(session, workspace["id"])
        latest = date.fromordinal(today_of(workspace).toordinal() + UPCOMING_DAYS)
        if not on_desk["starts_on"] < day <= latest:
            raise RejectionError(
                "not_upcoming", "Choose a day after the open session.", 409
            )
        found = (upcoming_sessions.c.workspace_id == workspace["id"]) & (
            upcoming_sessions.c.starts_on == day
        )
        if plan:
            await session.execute(
                pg_insert(upcoming_sessions)
                .values(workspace_id=workspace["id"], starts_on=day, **plan)
                .on_conflict_do_update(
                    index_elements=["workspace_id", "starts_on"], set_=plan
                )
            )
        await session.execute(
            delete(upcoming_sessions).where(
                found,
                upcoming_sessions.c.brief == "",
                upcoming_sessions.c.tune.is_(None),
            )
        )

    return change


def mark_entry(session_uuid: UUID, album_uuid: UUID, values: dict):
    """Set stars, Missed or a note on an entry in any session. Stars and Missed
    go on closed sessions only.

    Rating an entry that still has a verdict from before stars replaces the
    verdict, so its artists' marks are pinned first: a blocked artist stays
    blocked whatever the album now gets."""

    async def change(session, workspace):
        found = await session_or_404(session, workspace["id"], session_uuid)
        album = await album_or_404(session, workspace["id"], album_uuid)
        rating = "stars" in values
        if rating and found["closed_at"] is None:
            raise RejectionError(
                "session_open", "Stars go on sessions once they close.", 409
            )
        where = (
            spin_entries.c.session_id == found["id"],
            spin_entries.c.album_id == album,
        )
        verdict = (
            await session.execute(select(spin_entries.c.verdict).where(*where))
        ).first()
        if verdict is None:
            raise not_found("entry")
        written = values
        if rating and verdict[0]:
            await pin_marks(session, workspace, album)
            written = {**values, "verdict": None}
        if written:
            await session.execute(update(spin_entries).where(*where).values(**written))

    return change


async def pin_marks(session, workspace, album: int) -> None:
    """Store the marks the album's unmarked artists have from old verdicts."""
    unmarked = (
        await session.execute(
            select(artists.c.id, artists.c.uuid)
            .join(album_artists, album_artists.c.artist_id == artists.c.id)
            .where(album_artists.c.album_id == album, artists.c.marked_at.is_(None))
        )
    ).all()
    if not unmarked:
        return
    marks = (await repo.load(session, workspace["id"]))["artists"]
    now = datetime.now(UTC)
    for artist_id, uuid in unmarked:
        mark = marks[str(uuid)]
        on = mark["marked_on"]
        await session.execute(
            update(artists)
            .where(artists.c.id == artist_id)
            .values(
                mark=mark["mark"],
                marked_at=datetime.combine(date.fromisoformat(on), time(12), UTC)
                if on
                else now,
            )
        )


def mark_artist(artist_uuid: UUID, mark: str | None):
    """Favourite or block an artist, or clear the mark with None."""

    async def change(session, workspace):
        result = await session.execute(
            update(artists)
            .where(
                artists.c.workspace_id == workspace["id"],
                artists.c.uuid == artist_uuid,
            )
            .values(mark=mark, marked_at=datetime.now(UTC))
        )
        if not result.rowcount:
            raise not_found("artist")

    return change


def finalize(final: bool):
    """Lock the lineup for sending, or reopen it to refine."""

    async def change(session, workspace):
        on_desk = await repo.open_session(session, workspace["id"])
        if final and not await entries_of(session, on_desk["id"]):
            raise RejectionError("empty_session", "Add an album first.", 409)
        await session.execute(
            update(spin_sessions)
            .where(spin_sessions.c.id == on_desk["id"])
            .values(finalized_at=datetime.now(UTC) if final else None)
        )

    return change


async def close_and_start(session, workspace, on: date | None = None) -> None:
    """Close the open session, into History once it was sent, and start the
    next, dated `on` or the next scheduled day."""
    on_desk = await repo.open_session(session, workspace["id"])
    if not await entries_of(session, on_desk["id"]):
        raise RejectionError("session_empty", "Add an album before closing.", 409)
    await session.execute(
        update(spin_sessions)
        .where(spin_sessions.c.id == on_desk["id"])
        .values(closed_at=datetime.now(UTC))
    )
    # Play again soon and Must include last one session played, so one
    # closed unsent keeps them; Keep all week its days, whatever sessions
    # close in them.
    ended = today_of(workspace) - timedelta(days=g.WEEK_DAYS)
    spent = [and_(albums.c.again == "week", albums.c.again_on <= ended)]
    if on_desk["sent"] is not None:
        spent.append(
            and_(
                albums.c.id.in_(
                    select(spin_entries.c.album_id).where(
                        spin_entries.c.session_id == on_desk["id"]
                    )
                ),
                albums.c.again.in_(("soon", "must")),
            )
        )
    await session.execute(
        update(albums)
        .where(albums.c.workspace_id == workspace["id"], or_(*spent))
        .values(again=None, again_on=None)
    )
    starts = on or await next_day(session, workspace, on_desk["starts_on"])
    await open_on(session, workspace, starts)


def start_next():
    """Close the open session and start the next one."""

    async def change(session, workspace):
        await close_and_start(session, workspace)

    return change


def album_note(album_uuid: UUID, note: str):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        await session.execute(
            update(albums).where(albums.c.id == album).values(note=note)
        )

    return change


def album_again(album_uuid: UUID, again: str | None):
    """Mark an album Play again soon (`soon`), Must include (`must`) or Keep
    all week (`week`), or clear the mark with None. The session it next plays
    in clears the first two; Keep all week ends after its WEEK_DAYS."""

    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        await session.execute(
            update(albums)
            .where(albums.c.id == album)
            .values(again=again, again_on=again and today_of(workspace))
        )

    return change


def album_genre(album_uuid: UUID, genre: str):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        await session.execute(
            update(albums).where(albums.c.id == album).values(genre=genre)
        )

    return change


def kick(album_uuid: UUID, weeks: int | None):
    """Kick an album out for some weeks, or for good with None.
    Bring it back early with bring_back."""

    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        today = repo.today_in(workspace["time_zone"], datetime.now(UTC))
        until = weeks and date.fromordinal(today.toordinal() + 7 * weeks)
        await session.execute(
            update(albums)
            .where(albums.c.id == album)
            .values(kicked_on=today, kicked_until=until)
        )
        # Drafts that would bring it back are moot: dismiss them.
        refs = list(
            await session.scalars(
                select(service_links.c.ref).where(service_links.c.album_id == album)
            )
        )
        ways = [{"album_id": str(album_uuid)}, *({"spotify_ref": r} for r in refs)]
        drafted = proposals.c.input
        await session.execute(
            update(proposals)
            .where(
                proposals.c.workspace_id == workspace["id"],
                proposals.c.state == "pending",
                proposals.c.tool.in_(("propose_pick", "propose_feature")),
                or_(
                    *(drafted.contains(way) for way in ways),
                    *(drafted["albums"].contains([way]) for way in ways),
                ),
            )
            .values(state="dismissed", resolved_at=datetime.now(UTC))
        )

    return change


def bring_back(album_uuid: UUID):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        await session.execute(
            update(albums)
            .where(albums.c.id == album)
            .values(kicked_on=None, kicked_until=None)
        )

    return change


def unlink(album_uuid: UUID, service: str):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        await session.execute(
            delete(service_links).where(
                service_links.c.album_id == album, service_links.c.service == service
            )
        )

    return change


def set_rules(rules: r.Rules):
    async def change(session, workspace):
        _check_rules(rules)
        await session.execute(
            update(workspaces)
            .where(workspaces.c.id == workspace["id"])
            .values(policy=stored_rules(rules))
        )

    return change


def add_pick(album_uuid: UUID, reason: str):
    """Put an album in the Picks lane with the sourced reason the owner approved."""

    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        exists = await session.scalar(
            select(picks.c.id).where(
                picks.c.workspace_id == workspace["id"], picks.c.album_id == album
            )
        )
        if exists:
            raise RejectionError("already_picked", "That album is already a Pick.", 409)
        await session.execute(
            insert(picks).values(
                workspace_id=workspace["id"], album_id=album, reason=reason
            )
        )

    return change


def remove_pick(album_uuid: UUID):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        result = await session.execute(
            delete(picks).where(
                picks.c.workspace_id == workspace["id"], picks.c.album_id == album
            )
        )
        if not result.rowcount:
            raise not_found("pick")

    return change
