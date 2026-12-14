"""Copying weeks and daily mixes into spin sessions, on real Postgres."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, insert, select

from palinsesto.copy_sessions import copy_workspace
from palinsesto.models.accounts import workspaces
from palinsesto.models.catalog import albums
from palinsesto.models.schedules import schedules
from palinsesto.models.spin_sessions import spin_sessions
from palinsesto.models.weeks import daily_mixes, log_entries, weeks
from palinsesto.repositories.desk import today_in
from tests.integration.test_desk_api import run
from tests.integration.test_sources import library


def test_weeks_and_daily_mixes_become_sessions_with_their_verdicts():
    async def scenario(h):
        titles = await library(h)
        ids = {t: UUID(a["id"]) for t, a in titles.items()}
        lamps, orbit, ferry = ids["Tidal Lamps"], ids["Low Orbit"], ids["Night Ferry"]
        async with h.sessions() as db, db.begin():
            workspace = (
                (await db.execute(select(workspaces).order_by(workspaces.c.id.desc())))
                .mappings()
                .first()
            )
            wid = workspace["id"]
            # The release before: no sessions yet.
            await db.execute(
                delete(spin_sessions).where(spin_sessions.c.workspace_id == wid)
            )
            album_id = dict(
                (
                    await db.execute(
                        select(albums.c.uuid, albums.c.id).where(
                            albums.c.workspace_id == wid
                        )
                    )
                ).all()
            )
            now = datetime.now(UTC)
            today = today_in(workspace["time_zone"], now)
            monday = today - timedelta(days=today.weekday())
            closed, open_week = (
                await db.execute(
                    insert(weeks).returning(weeks.c.id, weeks.c.uuid),
                    [
                        {
                            "workspace_id": wid,
                            "starts_on": monday - timedelta(weeks=1),
                            "closed_at": now - timedelta(days=3),
                            "brief": "long drives",
                            "sent": {"playlist_ref": "spotify:playlist:w"},
                        },
                        {
                            "workspace_id": wid,
                            "starts_on": monday,
                            "closed_at": None,
                            "brief": "",
                            "sent": None,
                        },
                    ],
                )
            ).all()
            await db.execute(
                insert(log_entries),
                [
                    {
                        "week_id": closed.id,
                        "album_id": album_id[lamps],
                        "position": 0,
                        "lane": "gold",
                        "reason": "Heavy rotation in week 40.",
                        "verdict": "heavy",
                        "note": "Loud.",
                        "feature": "Harbour hour",
                    },
                    {
                        "week_id": open_week.id,
                        "album_id": album_id[orbit],
                        "position": 0,
                        "lane": "first",
                        "reason": "Never logged.",
                        "verdict": None,
                        "note": "",
                        "feature": None,
                    },
                ],
            )
            yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
            mixes = [
                # Sent yesterday and rated: the old album_ids order stands, and
                # a rated album that left the lineup comes along.
                {
                    "day": yesterday,
                    "album_ids": [orbit],
                    "sent": {"playlist_ref": "spotify:playlist:d", "album_ids": []},
                    "marks": {
                        str(orbit): {"verdict": "keep", "note": ""},
                        str(ferry): {"verdict": "pulled", "note": "No."},
                    },
                },
                # Today's, sent at 6 a.m.: it stays on the desk, finalized.
                {
                    "day": today,
                    "album_ids": [ferry, lamps],
                    "sent": {"playlist_ref": "spotify:playlist:t"},
                    "marks": {},
                },
                # A draft for tomorrow, never sent: left behind.
                {"day": tomorrow, "album_ids": [lamps], "sent": None, "marks": {}},
            ]
            await db.execute(
                insert(daily_mixes),
                [{"workspace_id": wid, "uuid": uuid4(), **m} for m in mixes],
            )
            await db.execute(
                insert(schedules).values(
                    workspace_id=wid,
                    kind="daily_mix",
                    enabled=True,
                    weekdays=0b10101,
                    at=datetime(2026, 1, 1, 6).time(),
                )
            )
            counts = await copy_workspace(db, workspace, now)
            # Running it again leaves the copy alone.
            assert await copy_workspace(db, workspace, now) == {
                "skipped": "has_sessions"
            }
            send_at = await db.scalar(
                select(schedules.c.send_at).where(schedules.c.workspace_id == wid)
            )

        assert counts == {
            "weeks": 2,
            "week_entries": 2,
            "daily_mixes": 2,
            "daily_albums": 4,
            "daily_verdicts": 2,
            "drafts_left_behind": 1,
            "on_desk": "today's daily mix",
            "schedule_keeps_sending": True,
            "values": {
                "lane first -> first_play": 1,
                "lane gold -> favourite": 1,
                "lane manual -> manual": 4,
                "verdict heavy -> favourite": 1,
                "verdict keep -> keep": 1,
                "verdict pulled -> not_for_me": 1,
                "verdict unrated -> unrated": 3,
            },
        }
        # The schedule keeps sending at the time it creates.
        assert send_at == datetime(2026, 1, 1, 6).time()
        desk = await h.call("GET", "/desk")
        by_day = [
            (s["starts_on"], s["name"], s["closed"], s["finalized"])
            for s in desk["spin_sessions"]
        ]
        week_name = f"Week {(monday - timedelta(weeks=1)).isocalendar().week}"
        # The log book in air order, then the session on the desk.
        days = [d for d, *_ in by_day[:3]]
        assert days == sorted(days) and by_day[3:] == [(str(today), "", False, True)]
        assert set(by_day[:3]) == {
            (str(monday - timedelta(weeks=1)), week_name, True, True),
            (str(monday), f"Week {monday.isocalendar().week}", True, True),
            (str(yesterday), "", True, True),
        }
        sessions = {(s["starts_on"], s["name"]): s for s in desk["spin_sessions"]}
        old = sessions[(str(monday - timedelta(weeks=1)), week_name)]
        aired = sessions[(str(yesterday), "")]
        on_desk = desk["spin_sessions"][-1]
        assert old["brief"] == "long drives"
        assert old["sent"] == {"playlist_ref": "spotify:playlist:w"}
        assert [
            (e["album_id"], e["lane"], e["verdict"], e["note"], e["feature"])
            for e in old["entries"]
        ] == [(str(lamps), "favourite", "favourite", "Loud.", "Harbour hour")]
        assert [(e["album_id"], e["lane"], e["verdict"]) for e in aired["entries"]] == [
            (str(orbit), "manual", "keep"),
            (str(ferry), "manual", "not_for_me"),
        ]
        assert [e["album_id"] for e in on_desk["entries"]] == [str(ferry), str(lamps)]
        # The verdicts feed the engine: Night Ferry's artist is Not for me.
        assert str(ferry) not in {c["album_id"] for c in desk["candidates"]}

    run(scenario)
