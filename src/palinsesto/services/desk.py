"""The desk: the catalog, weeks, log entries, verdicts and policy of one Workspace.

Every write locks the Workspace row, applies one change, and returns the whole
desk again, so the browser never reconciles partial state.
"""

import asyncio
from dataclasses import asdict, fields
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Integer,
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
from palinsesto.domains import features as f
from palinsesto.domains import flow, ratings
from palinsesto.domains import picks as p
from palinsesto.domains import rotation as r
from palinsesto.domains.playlist_names import playlist_name
from palinsesto.domains.show_sheet import Slot, day_cover, day_story
from palinsesto.domains.trails import KIND as TRAILS_KIND
from palinsesto.models.accounts import workspaces
from palinsesto.models.catalog import album_artists, albums, artists, service_links
from palinsesto.models.producer import picks, proposals
from palinsesto.models.weeks import daily_mixes, log_entries, weeks
from palinsesto.repositories import desk as repo
from palinsesto.repositories import jobs
from palinsesto.repositories import producer as producer_repo
from palinsesto.services.access import (
    AuthenticatedActor,
    RejectionError,
    owned_workspace,
)
from palinsesto.services.sources import TAG_KIND
from palinsesto.services.spotify import SYNC_KIND, needs_reconnect


def policy_of(stored: dict) -> r.Policy:
    known = {f.name for f in fields(r.Policy)}
    return r.Policy(**{k: v for k, v in stored.items() if k in known})


def domain(data: dict, policy: r.Policy) -> r.Desk:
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
            )
            for k, a in data["albums"].items()
        },
        weeks=tuple(
            r.Week(
                w["id"],
                date.fromisoformat(w["starts_on"]),
                tuple(
                    r.Entry(e["album_id"], e["lane"], e["reason"], e["verdict"])
                    for e in w["entries"]
                ),
                w["closed"],
            )
            for w in data["weeks"]
        ),
        policy=policy,
        days=tuple(
            r.Day(date.fromisoformat(day), daily_entries(mix, data["albums"]))
            for day, mix in sorted(data["daily"].items())
            if mix["sent"] or mix["marks"]
        ),
    )


def daily_entries(mix: dict, albums: dict) -> tuple[r.Entry, ...]:
    """What a day aired, with its aircheck verdicts. Unrated albums count only
    in the ratings book; the engine reads verdicts."""
    aired = [*(mix["sent"] or {}).get("album_ids", ()), *mix["marks"]]
    return tuple(
        r.Entry(a, "manual", "", mix["marks"].get(a, {}).get("verdict"))
        for a in dict.fromkeys(aired)
        if a in albums
    )


async def ensure_open_week(session, workspace) -> None:
    """A Workspace always has one week on the desk, starting this Monday at first."""
    if await repo.open_week(session, workspace["id"]):
        return
    monday = repo.monday_of(repo.today_in(workspace["time_zone"], datetime.now(UTC)))
    last = await session.scalar(
        select(func.max(weeks.c.starts_on)).where(
            weeks.c.workspace_id == workspace["id"]
        )
    )
    starts = (
        monday if last is None else max(monday, date.fromordinal(last.toordinal() + 7))
    )
    await session.execute(
        insert(weeks).values(workspace_id=workspace["id"], starts_on=starts)
    )


def picks_of(data: dict) -> list[p.Pick]:
    return [
        p.Pick(x["album_id"], x["reason"], date.fromisoformat(x["picked_on"]))
        for x in data["picks"]
    ]


def flow_of(desk: r.Desk, album_ids, slots: dict) -> list[dict]:
    """The flow lamps for one air order, given as album IDs."""
    order = [desk.albums[i] for i in album_ids if i in desk.albums]
    return [asdict(c) for c in flow.checks(order, slots["opener"], slots["closer"])]


def view(data: dict, policy: r.Policy) -> dict:
    """The desk as the browser reads it: records plus what the engine derives."""
    desk = domain(data, policy)
    current = desk.current
    connection = data.pop("connection")
    on_desk = data["weeks"][-1]
    return {
        **data,
        "daily": {
            day: {**mix, "flow": flow_of(desk, mix["album_ids"], mix)}
            for day, mix in data["daily"].items()
        },
        "flow": flow_of(desk, [e["album_id"] for e in on_desk["entries"]], on_desk),
        "policy": asdict(policy),
        "current_week_id": current.id,
        "week_numbers": {w.id: w.number for w in desk.weeks},
        "candidates": [asdict(c) for c in p.candidates(desk, picks_of(data))],
        "checks": [asdict(c) for c in r.checks(desk, current)],
        "ratings": asdict(ratings.book(desk)),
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
    data["picks"] = await producer_repo.picks_of(session, workspace_id)
    # Up next, oldest first: Picks marked for the next lineup whose album is
    # held and on no lineup yet. Removed from a lineup before it airs, an album
    # comes back.
    placed = {i for mix in data["daily"].values() for i in mix["album_ids"]}
    data["up_next"] = [
        x["album_id"]
        for x in reversed(data["picks"])
        if x["up_next"]
        and x["album_id"] in data["albums"]
        and not data["albums"][x["album_id"]]["kicked"]
        and x["album_id"] not in placed
    ]
    # Drafted Picks and Features from any agent or Trails, in the Picks lane.
    data["proposals"] = [
        proposal_view(row)
        for row in await producer_repo.proposals_of(
            session, workspace_id, tools=("propose_pick", "propose_feature")
        )
    ]
    return data


async def read(session, actor: AuthenticatedActor, workspace_uuid: UUID) -> dict:
    async with session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
        await ensure_open_week(session, workspace)
        data = await load(session, workspace["id"])
    return view(data, policy_of(workspace["policy"]))


async def write(session, actor, workspace_uuid, change) -> dict:
    """Run one change under the Workspace lock, then return the new desk."""
    async with session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
        await ensure_open_week(session, workspace)
        await change(session, workspace)
        # The lock still holds, so only the policy can have changed.
        policy = await session.scalar(
            select(workspaces.c.policy).where(workspaces.c.id == workspace["id"])
        )
        data = await load(session, workspace["id"])
    return view(data, policy_of(policy))


def not_found(what: str):
    return RejectionError(f"{what}_not_found", f"No such {what}.", 404)


async def album_or_404(session, workspace_id, album_uuid) -> int:
    found = await repo.album_id(session, workspace_id, album_uuid)
    if found is None:
        raise not_found("album")
    return found


async def week_or_404(session, workspace_id, week_uuid):
    row = (
        (
            await session.execute(
                select(weeks).where(
                    weeks.c.workspace_id == workspace_id, weeks.c.uuid == week_uuid
                )
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise not_found("week")
    return row


async def entries_of(session, week_id):
    return await repo.rows(
        session,
        select(log_entries)
        .where(log_entries.c.week_id == week_id)
        .order_by(log_entries.c.position),
    )


async def renumber(session, ordered_ids: list[int]) -> None:
    """Number the entries in order with one statement, at any length of week."""
    if not ordered_ids:
        return
    order = values(
        column("id", BigInteger), column("position", Integer), name="ordered"
    ).data([(entry_id, position) for position, entry_id in enumerate(ordered_ids)])
    await session.execute(
        update(log_entries)
        .where(log_entries.c.id == order.c.id)
        .values(position=order.c.position)
    )


# Changes. Each takes (session, workspace) once bound to its arguments.


async def send_daily(session, actor, workspace_uuid, day: date, spotify):
    async with session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid)

        async def send(*args):
            return await spotify.send(actor, workspace_uuid, *args)

        await deliver_daily(session, workspace, day, send)


async def deliver_daily(session, workspace, day: date, send) -> int:
    """Send a day's mix with `send(name, story, cover, refs, previous)`, and
    record it. Caller owns the transaction. Returns the track count."""
    # Serialize resends for this date without blocking the whole Workspace.
    mix = (
        (
            await session.execute(
                select(daily_mixes)
                .where(
                    daily_mixes.c.workspace_id == workspace["id"],
                    daily_mixes.c.day == day,
                )
                .with_for_update()
            )
        )
        .mappings()
        .first()
    )
    if not mix or not mix["album_ids"]:
        raise RejectionError("empty_mix", "Add an album first.", 409)
    ids = mix["album_ids"]
    linked = {
        r["uuid"]: r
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
                .where(
                    albums.c.workspace_id == workspace["id"],
                    albums.c.uuid.in_(ids),
                    service_links.c.service == "spotify",
                )
            )
        ).mappings()
    }
    if len(linked) != len(ids):
        raise RejectionError(
            "missing_link", "Remove albums without Spotify links first.", 409
        )
    credited: dict[int, list[str]] = {}
    for album_id, name in await session.execute(
        select(album_artists.c.album_id, artists.c.name)
        .join(artists, artists.c.id == album_artists.c.artist_id)
        .where(album_artists.c.album_id.in_([row["id"] for row in linked.values()]))
        .order_by(album_artists.c.position)
    ):
        credited.setdefault(album_id, []).append(name)
    slots = [
        Slot(
            linked[i]["title"],
            ", ".join(credited.get(linked[i]["id"], [])),
            linked[i]["genre"],
            linked[i]["seconds"],
        )
        for i in ids
    ]
    hours = (await repo.mix_settings(session, workspace["id"]))["hours"]
    cover = await asyncio.to_thread(day_cover, day, slots, hours)
    previous = (mix["sent"] or {}).get("playlist_ref")
    template = (await repo.playlist_names(session, workspace["id"]))["daily"]
    playlist, tracks = await send(
        playlist_name(template, day),
        day_story(day, slots),
        cover,
        [linked[i]["ref"] for i in ids],
        previous,
    )
    await session.execute(
        update(daily_mixes)
        .where(daily_mixes.c.id == mix["id"])
        .values(
            sent={
                "at": datetime.now(UTC).isoformat(),
                "service": "spotify",
                "playlist_ref": playlist,
                "album_ids": [str(i) for i in ids],
                "tracks": tracks,
                "left_out": 0,
            }
        )
    )
    return tracks


def save_mix_settings(settings: dict):
    async def change(session, workspace):
        await session.execute(
            update(workspaces)
            .where(workspaces.c.id == workspace["id"])
            .values(mix_settings=settings)
        )

    return change


def save_playlist_names(templates: dict):
    async def change(session, workspace):
        await session.execute(
            update(workspaces)
            .where(workspaces.c.id == workspace["id"])
            .values(playlist_names=templates)
        )

    return change


def slot_values(album_ids: list[UUID], slots: dict | None, stored) -> dict:
    """Opener and closer columns for a new order.

    `slots` holds the pins the owner chose ({"opener": …, "closer": …}); None
    keeps the stored ones. A pin whose album left the order is dropped.
    """
    chosen = (
        slots
        if slots is not None
        else {
            slot: stored and stored[f"{slot}_album_id"] for slot in ("opener", "closer")
        }
    )
    opener, closer = chosen.get("opener"), chosen.get("closer")
    if slots is not None and (
        any(pin is not None and pin not in album_ids for pin in (opener, closer))
        or (opener is not None and opener == closer and len(album_ids) > 1)
    ):
        raise RejectionError(
            "invalid_slots", "Pin an opener and a different closer from the order.", 422
        )
    return {
        "opener_album_id": opener if opener in album_ids else None,
        "closer_album_id": closer if closer in album_ids else None,
    }


def save_daily(day: date, album_ids: list[UUID], slots: dict | None = None):
    """Save a day's order; `slots` sets its opener and closer, None keeps them."""

    async def change(session, workspace):
        valid = await session.scalars(
            select(albums.c.uuid).where(
                albums.c.workspace_id == workspace["id"], albums.c.uuid.in_(album_ids)
            )
        )
        if len(valid.all()) != len(album_ids):
            raise RejectionError(
                "invalid_mix", "Choose distinct albums from your Library.", 422
            )
        stored = (
            (
                await session.execute(
                    select(
                        daily_mixes.c.opener_album_id, daily_mixes.c.closer_album_id
                    ).where(
                        daily_mixes.c.workspace_id == workspace["id"],
                        daily_mixes.c.day == day,
                    )
                )
            )
            .mappings()
            .first()
            if slots is None
            else None
        )
        row = {"album_ids": album_ids, **slot_values(album_ids, slots, stored)}
        await session.execute(
            pg_insert(daily_mixes)
            .values(workspace_id=workspace["id"], day=day, **row)
            .on_conflict_do_update(index_elements=["workspace_id", "day"], set_=row)
        )

    return change


def set_order(album_ids: list[UUID], slots: dict):
    """Put the open week's log in this order, with its opener and closer."""

    async def change(session, workspace):
        week = await repo.open_week(session, workspace["id"])
        entries = await repo.rows(
            session,
            select(log_entries.c.id, log_entries.c.feature, albums.c.uuid)
            .join(albums, albums.c.id == log_entries.c.album_id)
            .where(log_entries.c.week_id == week["id"]),
        )
        by_album = {e["uuid"]: e["id"] for e in entries}
        if len(album_ids) != len(by_album) or set(album_ids) != set(by_album):
            raise RejectionError(
                "stale_order", "The log changed. Sequence it again.", 409
            )
        # A Feature's albums stay together where its first one lands.
        feature = {e["id"]: e["feature"] for e in entries}
        await renumber(
            session, f.keep_blocks([by_album[a] for a in album_ids], feature)
        )
        await session.execute(
            update(weeks)
            .where(weeks.c.id == week["id"])
            .values(**slot_values(album_ids, slots, None))
        )

    return change


def add_entry(album_uuid: UUID):
    """Add an album to the open week; its lane and reason come from the engine."""

    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        week = await repo.open_week(session, workspace["id"])
        existing = await entries_of(session, week["id"])
        if any(e["album_id"] == album for e in existing):
            return
        data = await load(session, workspace["id"])
        desk = domain(data, policy_of(workspace["policy"]))
        entry = p.entry_for(desk, picks_of(data), str(album_uuid))
        await session.execute(
            insert(log_entries).values(
                week_id=week["id"],
                album_id=album,
                position=len(existing),
                lane=entry.lane,
                reason=entry.reason,
            )
        )
        await session.execute(
            update(weeks)
            .where(weeks.c.id == week["id"])
            .values(skipped=[s for s in week["skipped"] if s != album_uuid])
        )

    return change


def remove_entry(album_uuid: UUID):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        week = await repo.open_week(session, workspace["id"])
        await session.execute(
            delete(log_entries).where(
                log_entries.c.week_id == week["id"], log_entries.c.album_id == album
            )
        )
        # A pulled album is no longer the opener or closer.
        for slot in ("opener_album_id", "closer_album_id"):
            if week[slot] == album_uuid:
                await session.execute(
                    update(weeks).where(weeks.c.id == week["id"]).values({slot: None})
                )
        left = await entries_of(session, week["id"])
        await dissolve(session, left)
        await renumber(session, [e["id"] for e in left])

    return change


async def dissolve(session, entries) -> None:
    """Clear the title of a Feature left with fewer than two albums."""
    alone = f.orphans({e["id"]: e["feature"] for e in entries})
    if alone:
        await session.execute(
            update(log_entries).where(log_entries.c.id.in_(alone)).values(feature=None)
        )


def move_entry(album_uuid: UUID, to: int):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        week = await repo.open_week(session, workspace["id"])
        entries = await entries_of(session, week["id"])
        moving = next((e["id"] for e in entries if e["album_id"] == album), None)
        if moving is None:
            raise not_found("entry")
        feature = {e["id"]: e["feature"] for e in entries}
        await renumber(session, f.move([e["id"] for e in entries], feature, moving, to))

    return change


def add_feature(title: str, album_uuids: list[UUID], reason: str):
    """Make a Feature on the open week: its albums go on the log (at the end,
    unless some are there already) and air together under one title."""

    async def change(session, workspace):
        if not f.MIN <= len(set(album_uuids)) <= f.MAX:
            raise RejectionError(
                "invalid_feature", "A Feature has two or three albums.", 422
            )
        ids = [await album_or_404(session, workspace["id"], a) for a in album_uuids]
        week = await repo.open_week(session, workspace["id"])
        entries = await entries_of(session, week["id"])
        taken = {e["feature"] for e in entries if e["feature"]}
        if title in taken:
            raise RejectionError(
                "feature_exists", "This week already has a Feature by that name.", 409
            )
        if any(e["album_id"] in ids and e["feature"] for e in entries):
            raise RejectionError(
                "in_feature", "One of these albums is already in a Feature.", 409
            )
        data = await load(session, workspace["id"])
        desk = domain(data, policy_of(workspace["policy"]))
        logged = {e["album_id"] for e in entries}
        for position, (album, album_uuid) in enumerate(
            zip(ids, album_uuids, strict=True), start=len(entries)
        ):
            if album in logged:
                continue
            entry = p.entry_for(desk, picks_of(data), str(album_uuid))
            if entry.lane == "manual":
                entry = r.Entry(entry.album_id, "pick", reason)
            await session.execute(
                insert(log_entries).values(
                    week_id=week["id"],
                    album_id=album,
                    position=position,
                    lane=entry.lane,
                    reason=entry.reason,
                    feature=title,
                )
            )
        await session.execute(
            update(log_entries)
            .where(log_entries.c.week_id == week["id"], log_entries.c.album_id.in_(ids))
            .values(feature=title)
        )
        now = await entries_of(session, week["id"])
        await renumber(
            session,
            f.keep_blocks([e["id"] for e in now], {e["id"]: e["feature"] for e in now}),
        )

    return change


def clear_feature(title: str):
    """Break a Feature up: its albums stay on the log, no longer a block."""

    async def change(session, workspace):
        week = await repo.open_week(session, workspace["id"])
        await session.execute(
            update(log_entries)
            .where(log_entries.c.week_id == week["id"], log_entries.c.feature == title)
            .values(feature=None)
        )

    return change


def skip(album_uuid: UUID | None):
    """Skip an album for this week, or bring every skipped album back (None)."""

    async def change(session, workspace):
        week = await repo.open_week(session, workspace["id"])
        if album_uuid is None:
            skipped = []
        else:
            await album_or_404(session, workspace["id"], album_uuid)
            skipped = list(dict.fromkeys([*week["skipped"], album_uuid]))
        await session.execute(
            update(weeks).where(weeks.c.id == week["id"]).values(skipped=skipped)
        )

    return change


def set_brief(brief: str):
    """Set the open week's brief: one line of mood the Producer reads."""

    async def change(session, workspace):
        week = await repo.open_week(session, workspace["id"])
        await session.execute(
            update(weeks).where(weeks.c.id == week["id"]).values(brief=brief)
        )

    return change


def mark_entry(week_uuid: UUID, album_uuid: UUID, values: dict):
    """Set a verdict or note on a log entry in any week."""

    async def change(session, workspace):
        week = await week_or_404(session, workspace["id"], week_uuid)
        album = await album_or_404(session, workspace["id"], album_uuid)
        if "verdict" in values and week["closed_at"] is None:
            raise RejectionError(
                "week_open", "Verdicts go on closed weeks in the log book.", 409
            )
        result = await session.execute(
            update(log_entries)
            .where(log_entries.c.week_id == week["id"], log_entries.c.album_id == album)
            .values(**values)
        )
        if not result.rowcount:
            raise not_found("entry")

    return change


def mark_daily(day: date, album_uuid: UUID, values: dict):
    """Set a verdict or note on an album of a daily mix once its day has aired."""

    async def change(session, workspace):
        today = repo.today_in(workspace["time_zone"], datetime.now(UTC))
        if "verdict" in values and day >= today:
            raise RejectionError(
                "not_aired", "Verdicts go on a day's mix once the day is over.", 409
            )
        mix = (
            (
                await session.execute(
                    select(daily_mixes).where(
                        daily_mixes.c.workspace_id == workspace["id"],
                        daily_mixes.c.day == day,
                    )
                )
            )
            .mappings()
            .first()
        )
        aired = {*(mix["album_ids"] if mix else ())}
        aired |= {UUID(a) for a in ((mix and mix["sent"]) or {}).get("album_ids", ())}
        if album_uuid not in aired:
            raise not_found("entry")
        key = str(album_uuid)
        mark = {**mix["marks"].get(key, {"verdict": None, "note": ""}), **values}
        marks = {**mix["marks"], key: mark}
        if not (mark.get("verdict") or mark.get("note")):
            del marks[key]
        await session.execute(
            update(daily_mixes).where(daily_mixes.c.id == mix["id"]).values(marks=marks)
        )

    return change


def close_week():
    """Move the open week to the log book and put the next one on the desk."""

    async def change(session, workspace):
        week = await repo.open_week(session, workspace["id"])
        if not await entries_of(session, week["id"]):
            raise RejectionError("week_empty", "Add an album before closing.", 409)
        await session.execute(
            update(weeks)
            .where(weeks.c.id == week["id"])
            .values(closed_at=datetime.now(UTC))
        )
        monday = repo.monday_of(
            repo.today_in(workspace["time_zone"], datetime.now(UTC))
        )
        starts = r.next_week_start(r.Week("", week["starts_on"], (), True), monday)
        await session.execute(
            insert(weeks).values(workspace_id=workspace["id"], starts_on=starts)
        )

    return change


def album_note(album_uuid: UUID, note: str):
    async def change(session, workspace):
        album = await album_or_404(session, workspace["id"], album_uuid)
        await session.execute(
            update(albums).where(albums.c.id == album).values(note=note)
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
    """Kick an album out of the crate for some weeks, or for good with None.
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


def set_policy(policy: r.Policy):
    async def change(session, workspace):
        if policy.min_hours >= policy.max_hours:
            raise RejectionError(
                "invalid_policy", "The minimum must be shorter than the maximum.", 422
            )
        await session.execute(
            update(workspaces)
            .where(workspaces.c.id == workspace["id"])
            .values(policy=asdict(policy))
        )

    return change


def record_sent(sent: dict):
    async def change(session, workspace):
        week = await repo.open_week(session, workspace["id"])
        await session.execute(
            update(weeks).where(weeks.c.id == week["id"]).values(sent=sent)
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
