"""Operator-only: copy each Workspace's weeks and daily mixes into spin sessions.

Run it once in a trusted terminal with the migration owner's DATABASE_URL,
after migration 0023 and before the build that reads sessions. `--dry-run`
copies inside a transaction it rolls back and prints counts only, never
titles. A Workspace that already has sessions is left alone.

- Every week becomes a session named for it ("Week 50"), with its entries,
  verdicts, notes, Features, brief, skips, pins and sent playlist.
- Every daily mix that was sent or rated becomes a session for its day. Its
  albums have no lane (Search), as daily mixes had none, and its aircheck
  marks become their verdicts and notes. Drafts never sent or rated stay
  behind and are counted.
- Today's daily mix stays on the desk if it has albums, otherwise the open
  week does; every other session is closed into the log book.
- An enabled daily mix schedule keeps sending: it sends at the time it
  creates.
- Lanes and verdicts take their plain names (LANE, VERDICT). A value
  outside the maps stops the copy, and the report counts every old value.

The old tables are not touched, so the release before can still run.
"""

import argparse
import asyncio
import json
from collections import Counter
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import insert, select, update

from palinsesto.db import async_session, engine
from palinsesto.domains import schedules as cadence
from palinsesto.domains.rotation import week_number
from palinsesto.models.accounts import workspaces
from palinsesto.models.catalog import albums
from palinsesto.models.schedules import schedules
from palinsesto.models.spin_sessions import spin_entries, spin_sessions
from palinsesto.models.weeks import daily_mixes, log_entries, weeks
from palinsesto.repositories.desk import rows, today_in

SEARCH_REASON = "Added from your library."
LANE = {
    "current": "new_release",
    "first": "first_play",
    "gold": "favourite",
    "recurrent": "kept_artist",
    "pick": "pick",
    "manual": "manual",
}
VERDICT = {
    "heavy": "favourite",
    "keep": "keep",
    "neutral": "neutral",
    "pulled": "not_for_me",
    None: None,
}


async def copy_workspace(session, workspace, now: datetime) -> dict:
    """Copy one Workspace. Returns its counts."""
    wid = workspace["id"]
    if await session.scalar(
        select(spin_sessions.c.id).where(spin_sessions.c.workspace_id == wid).limit(1)
    ):
        return {"skipped": "has_sessions"}
    today = today_in(workspace["time_zone"], now)
    album_of = dict(
        (
            await session.execute(
                select(albums.c.uuid, albums.c.id).where(albums.c.workspace_id == wid)
            )
        ).all()
    )
    week_rows = await rows(
        session,
        select(weeks).where(weeks.c.workspace_id == wid).order_by(weeks.c.starts_on),
    )
    entries = await rows(
        session,
        select(log_entries)
        .join(weeks, weeks.c.id == log_entries.c.week_id)
        .where(weeks.c.workspace_id == wid)
        .order_by(log_entries.c.position),
    )
    mixes = await rows(
        session,
        select(daily_mixes)
        .where(daily_mixes.c.workspace_id == wid)
        .order_by(daily_mixes.c.day),
    )

    def lineup(mix) -> list[UUID]:
        """A mix's albums in order: its lineup, or what it last sent, then any
        album it rated that has since left the lineup."""
        ids = list(mix["album_ids"]) or [
            UUID(a) for a in (mix["sent"] or {}).get("album_ids", [])
        ]
        ids += [UUID(a) for a in mix["marks"] if UUID(a) not in ids]
        return [a for a in dict.fromkeys(ids) if a in album_of]

    todays = next((m for m in mixes if m["day"] == today and lineup(m)), None)
    copied = [m for m in mixes if m is todays or m["sent"] or m["marks"]]
    counts = {
        "weeks": len(week_rows),
        "week_entries": len(entries),
        "daily_mixes": len(copied),
        "daily_albums": sum(len(lineup(m)) for m in copied),
        "daily_verdicts": sum(
            1 for m in copied for x in m["marks"].values() if x.get("verdict")
        ),
        "drafts_left_behind": len(mixes) - len(copied),
        "on_desk": "today's daily mix" if todays else "open week",
    }
    # Every old value with its count, "lane current -> new_release": 3, so the
    # dry run shows the mapping on real rows. KeyError on anything unmapped.
    mapped: Counter[str] = Counter()

    def lane(old: str) -> str:
        mapped[f"lane {old} -> {LANE[old]}"] += 1
        return LANE[old]

    def verdict(old: str | None) -> str | None:
        mapped[f"verdict {old or 'unrated'} -> {VERDICT[old] or 'unrated'}"] += 1
        return VERDICT[old]

    async def add(source, starts_on, name, closed_at, sent) -> int:
        # Today's mix, already sent, stays finalized; the log book is.
        finalized = closed_at or (now if sent and source is todays else None)
        return await session.scalar(
            insert(spin_sessions)
            .values(
                uuid=source["uuid"],
                workspace_id=wid,
                starts_on=starts_on,
                name=name,
                closed_at=closed_at,
                finalized_at=finalized,
                sent=sent,
                skipped=source.get("skipped", []),
                brief=source.get("brief", ""),
                opener_album_id=source["opener_album_id"],
                closer_album_id=source["closer_album_id"],
            )
            .returning(spin_sessions.c.id)
        )

    by_week: dict[int, list] = {}
    for e in entries:
        by_week.setdefault(e["week_id"], []).append(e)
    for w in week_rows:
        open_now = w["closed_at"] is None and todays is None
        new = await add(
            w,
            w["starts_on"],
            f"Week {week_number(w['starts_on'])}",
            None if open_now else (w["closed_at"] or now),
            w["sent"],
        )
        for position, e in enumerate(by_week.get(w["id"], [])):
            await session.execute(
                insert(spin_entries).values(
                    session_id=new,
                    album_id=e["album_id"],
                    position=position,
                    lane=lane(e["lane"]),
                    reason=e["reason"],
                    verdict=verdict(e["verdict"]),
                    note=e["note"],
                    feature=e["feature"],
                )
            )
    for m in copied:
        new = await add(m, m["day"], "", None if m is todays else now, m["sent"])
        for position, album in enumerate(lineup(m)):
            mark = m["marks"].get(str(album), {})
            await session.execute(
                insert(spin_entries).values(
                    session_id=new,
                    album_id=album_of[album],
                    position=position,
                    lane=lane("manual"),
                    reason=SEARCH_REASON,
                    verdict=verdict(mark.get("verdict")),
                    note=mark.get("note") or "",
                )
            )
    kept_sending = await session.execute(
        update(schedules)
        .where(
            schedules.c.workspace_id == wid,
            schedules.c.kind == cadence.NEW_SESSION,
            schedules.c.enabled,
        )
        .values(send_at=schedules.c.at)
    )
    counts["schedule_keeps_sending"] = bool(kept_sending.rowcount)
    counts["values"] = dict(sorted(mapped.items()))
    return counts


async def copy(dry_run: bool) -> dict:
    now = datetime.now(UTC)
    report: dict = {}
    try:
        async with async_session() as session, session.begin() as transaction:
            for workspace in await rows(session, select(workspaces)):
                report[str(workspace["uuid"])] = await copy_workspace(
                    session, workspace, now
                )
            if dry_run:
                await transaction.rollback()
    finally:
        await engine.dispose()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    report = asyncio.run(copy(args.dry_run))
    print(json.dumps({"dry_run": args.dry_run, "workspaces": report}, indent=2))
