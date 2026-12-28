"""Schedules on real Postgres: new spin sessions, syncs and tagging.

The scheduler is driven with an explicit `now`, so no test waits for a clock.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from palinsesto.domains import spotify_budget as budget
from palinsesto.models.connections import connections
from palinsesto.routers.schedules import schedules_for
from tests.fakes import spotify_server as spotify
from tests.integration.test_desk_api import run
from tests.integration.test_sources import library

# A Monday at least a week ahead, at 11:30 UTC: 6:30 a.m. in New York.
TODAY = datetime.now(UTC).date()
MONDAY = TODAY + timedelta(days=7 - TODAY.weekday() + 7)
MONDAY_630 = datetime(MONDAY.year, MONDAY.month, MONDAY.day, 11, 30, tzinfo=UTC)
NEW_SESSION = {
    "enabled": True,
    "days": [0, 2, 4],
    "time": "06:00",
    "send_time": "09:00",
}
HOURS = timedelta(hours=1)


def on(days: int) -> str:
    return (MONDAY + timedelta(days=days)).isoformat()


def test_a_failed_scheduled_send_leaves_its_playlist_for_the_owners_send():
    async def scenario(h):
        await library(h)
        scheduler = schedules_for(h.app)
        await h.call("PUT", "/schedules/daily_mix", json=NEW_SESSION)
        try:
            await scheduler.tick(MONDAY_630)
            await h.run_jobs()
            # Spotify creates the playlist, then refuses its tracks.
            h.spotify.item_writes_left = 0
            assert await scheduler.tick(MONDAY_630 + 3 * HOURS) == 1
            desk = await h.run_jobs()
            ran = (await h.call("GET", "/schedules"))["schedules"][0]["last"]
            assert ran["outcome"] == "failed"
            assert ran["error"] == "spotify_unavailable"
            assert desk["spin_sessions"][-1]["sent"] is None
            [key] = h.spotify.playlists
            # It is not retried on its own the same morning.
            assert await scheduler.tick(MONDAY_630 + 3 * HOURS + HOURS / 2) == 0

            h.spotify.item_writes_left = None
            desk = await h.call("POST", "/spotify/send")
            monday = desk["spin_sessions"][-1]
            assert monday["sent"]["playlist_ref"] == f"spotify:playlist:{key}"
            assert list(h.spotify.playlists) == [key]
            assert len(h.spotify.playlists[key]["items"]) == monday["sent"]["tracks"]
        finally:
            # Other tests share the database and tick every Workspace.
            await h.call(
                "PUT", "/schedules/daily_mix", json={**NEW_SESSION, "enabled": False}
            )

    run(scenario)


def test_a_scheduled_session_is_generated_then_sent_once():
    async def scenario(h):
        albums = await library(h)
        scheduler = schedules_for(h.app)
        listed = await h.call("GET", "/schedules")
        assert listed["time_zone"] == "America/New_York"
        assert [(s["kind"], s["enabled"]) for s in listed["schedules"]] == [
            ("daily_mix", False),
            ("discover", False),
            ("library_sync", False),
            ("genre_tagging", False),
        ]
        await h.call(
            "PUT", "/schedules/daily_mix", status=422, json={**NEW_SESSION, "days": []}
        )
        await h.call(
            "PUT",
            "/schedules/daily_mix",
            status=422,
            json={**NEW_SESSION, "time": "6am"},
        )
        saved = await h.call("PUT", "/schedules/daily_mix", json=NEW_SESSION)
        new_session = saved["schedules"][0]
        assert new_session["days"] == [0, 2, 4] and new_session["time"] == "06:00"
        assert new_session["send_time"] == "09:00"
        # Next runs are the next Monday, Wednesday or Friday at 6 and 9 in New York.
        upcoming = datetime.fromisoformat(new_session["next_run"])
        assert (upcoming.weekday(), upcoming.hour) in {(0, 6), (2, 6), (4, 6)}
        assert datetime.fromisoformat(new_session["next_send"]).hour == 9

        def last():
            return h.call("GET", "/schedules")

        try:
            # 5:59 a.m. is not due; Tuesday never is.
            assert await scheduler.tick(MONDAY_630 - timedelta(minutes=31)) == 0
            assert await scheduler.tick(MONDAY_630 + timedelta(days=1)) == 0
            tidal = albums["Tidal Lamps"]["id"]
            assert await scheduler.tick(MONDAY_630) >= 1
            # A second check the same morning starts nothing new.
            await scheduler.tick(MONDAY_630 + timedelta(minutes=5))
            before = len(h.spotify.playlists)
            desk = await h.run_jobs()
            # At 6 the empty open session became Monday's, generated.
            assert len(desk["spin_sessions"]) == 1
            monday = desk["spin_sessions"][-1]
            ids = {e["album_id"] for e in monday["entries"]}
            assert monday["starts_on"] == on(0) and len(ids) >= 2
            assert not monday["finalized"] and monday["sent"] is None
            assert len(h.spotify.playlists) == before
            assert (await last())["schedules"][0]["last"]["outcome"] == "generated"

            async def spent():
                async with h.sessions() as db:
                    stored = await db.scalar(
                        select(connections.c.spent).where(h.my_connection())
                    )
                now = datetime.now(UTC)
                return budget.used(stored, True, now), budget.used(stored, False, now)

            # At 9 it is sequenced, finalized and sent, on the automated cap.
            automated, manual = await spent()
            assert await scheduler.tick(MONDAY_630 + 3 * HOURS) == 1
            desk = await h.run_jobs()
            after = await spent()
            assert after[0] > automated and after[1] == manual
            monday = desk["spin_sessions"][-1]
            order = [e["album_id"] for e in monday["entries"]]
            assert set(order) == ids and monday["finalized"]
            assert monday["sent"]["album_ids"] == order
            assert len(h.spotify.playlists) == before + 1
            # No artist twice in one session.
            leads = [desk["albums"][i]["artist_ids"][0] for i in order]
            assert len(leads) == len(set(leads))
            ran = (await last())["schedules"][0]["last"]
            assert ran["on"] == on(0) and ran["outcome"] == "sent"
            assert ran["detail"]["sequenced_by"] == "rules"  # the stub has no key
            assert ran["detail"]["albums"] == len(order)

            # Wednesday closes Monday's session and never repeats its albums.
            await scheduler.tick(MONDAY_630 + timedelta(days=2))
            desk = await h.run_jobs()
            assert [(s["starts_on"], s["closed"]) for s in desk["spin_sessions"]] == [
                (on(0), True),
                (on(2), False),
            ]
            wednesday = [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]]
            assert wednesday and not set(wednesday) & ids

            # Started and sent by hand, Friday's session is kept at 6 and at 9.
            desk = await h.call("POST", "/spin-session/next")
            assert desk["spin_sessions"][-1]["starts_on"] == on(4)
            await h.call("PUT", "/spin-session/lineup", json={"album_ids": [tidal]})
            await h.call("POST", "/spotify/send")
            for hours in (0, 3):
                await scheduler.tick(MONDAY_630 + timedelta(days=4) + hours * HOURS)
                desk = await h.run_jobs()
                entries = desk["spin_sessions"][-1]["entries"]
                assert [e["album_id"] for e in entries] == [tidal]
                assert (await last())["schedules"][0]["last"]["outcome"] == "kept"

            # Without a send time, the next Monday is generated and waits.
            await h.call(
                "PUT", "/schedules/daily_mix", json={**NEW_SESSION, "send_time": None}
            )
            before = len(h.spotify.playlists)
            await scheduler.tick(MONDAY_630 + timedelta(days=7))
            assert await scheduler.tick(MONDAY_630 + timedelta(days=7) + 3 * HOURS) == 0
            desk = await h.run_jobs()
            waiting = desk["spin_sessions"][-1]
            assert waiting["starts_on"] == on(7) and waiting["entries"]
            assert not waiting["finalized"] and waiting["sent"] is None
            assert len(h.spotify.playlists) == before

            # Opt-in sync and tagging queue their jobs. Without Spotify, Generate
            # still runs at 6 and tagging starts; a sync and sending at 9 are
            # skipped with the reason.
            await h.call("PUT", "/schedules/daily_mix", json=NEW_SESSION)
            for kind in ("library_sync", "genre_tagging"):
                await h.call(
                    "PUT", f"/schedules/{kind}", json={**NEW_SESSION, "days": [0]}
                )
            async with h.sessions() as db, db.begin():
                await db.execute(
                    connections.update()
                    .where(connections.c.client_id == spotify.CLIENT_ID)
                    .values(state="error", error="invalid_grant")
                )
            await scheduler.tick(MONDAY_630 + timedelta(days=14))
            listed = {s["kind"]: s["last"] for s in (await last())["schedules"]}
            assert listed["daily_mix"]["outcome"] == "queued"
            assert listed["library_sync"]["outcome"] == "skipped"
            assert listed["genre_tagging"]["outcome"] == "started"
            desk = await h.run_jobs()
            assert desk["tagging"]["state"] == "succeeded"
            assert desk["spin_sessions"][-1]["starts_on"] == on(14)
            # Closed by the 6 a.m. Generate or by hand, only the sessions sent
            # first played: Wednesday's and the waiting Monday's never did, so
            # History, Stats and the six days leave them out.
            assert [(s["starts_on"], s["played"]) for s in desk["spin_sessions"]] == [
                (on(0), True),
                (on(2), False),
                (on(4), True),
                (on(7), False),
                (on(14), False),
            ]
            assert desk["spin_sessions"][3]["closed"]
            assert desk["stats"]["closed_sessions"] == 2
            await scheduler.tick(MONDAY_630 + timedelta(days=14) + 3 * HOURS)
            listed = {s["kind"]: s["last"] for s in (await last())["schedules"]}
            assert listed["daily_mix"]["outcome"] == "skipped"
            assert listed["daily_mix"]["error"] == "spotify_invalid_grant"
        finally:
            # Other tests share the database and tick every Workspace.
            for kind in ("daily_mix", "library_sync", "genre_tagging"):
                await h.call(
                    "PUT", f"/schedules/{kind}", json={**NEW_SESSION, "enabled": False}
                )

    run(scenario)


def test_a_scheduled_session_opens_with_the_brief_and_tune_written_ahead():
    async def scenario(h):
        await library(h)
        scheduler = schedules_for(h.app)
        await h.call("PUT", "/schedules/daily_mix", json=NEW_SESSION)
        short = {
            "discovery": 80,
            "era": 30,
            "variety": 50,
            "album_length": 50,
            "track_length": 50,
            "hours": 1,
        }
        try:
            desk = await h.call("GET", "/desk")
            today = desk["spin_sessions"][-1]["starts_on"]
            usual = desk["usual_tune"]
            assert usual["hours"] == 4 and desk["tune"] == usual
            # Only a day after the open session's, and not too far ahead.
            for day in (today, (TODAY + timedelta(days=61)).isoformat()):
                refused = await h.call(
                    "PUT", f"/upcoming-sessions/{day}", status=409, json={"brief": "x"}
                )
                assert refused["detail"]["code"] == "not_upcoming"

            path = f"/upcoming-sessions/{on(0)}"
            await h.call("PUT", path, json={"brief": "  slow   morning "})
            desk = await h.call("PUT", path, json={"tune": short})
            # Each write keeps what the other wrote.
            assert desk["upcoming_sessions"] == [
                {"starts_on": on(0), "brief": "slow morning", "tune": short}
            ]
            # One left with no brief and the Workspace's Tune is gone.
            await h.call("PUT", f"/upcoming-sessions/{on(2)}", json={"brief": "x"})
            desk = await h.call(
                "PUT", f"/upcoming-sessions/{on(2)}", json={"brief": "", "tune": None}
            )
            assert [u["starts_on"] for u in desk["upcoming_sessions"]] == [on(0)]
            # The open session is untouched.
            assert desk["tune"] == usual and desk["spin_sessions"][-1]["brief"] == ""

            await scheduler.tick(MONDAY_630)
            desk = await h.run_jobs()
            monday = desk["spin_sessions"][-1]
            assert monday["starts_on"] == on(0)
            assert monday["brief"] == "slow morning" and monday["tune"] == short
            assert monday["entries"]
            # Generate, Refine and Sequence read this Tune: the day's sliders.
            assert desk["tune"] == {**usual, **short}
            assert desk["usual_tune"] == usual and desk["upcoming_sessions"] == []

            desk = await h.call("PUT", "/spin-session/tune", json={"tune": None})
            assert desk["tune"] == usual and desk["spin_sessions"][-1]["tune"] is None
        finally:
            # Other tests share the database and tick every Workspace.
            await h.call(
                "PUT", "/schedules/daily_mix", json={**NEW_SESSION, "enabled": False}
            )

    run(scenario)


def test_the_scheduler_sleeps_until_the_next_schedule_time():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        scheduler = schedules_for(h.app)
        york = ZoneInfo("America/New_York")

        async def due_at(now):
            due = await scheduler.next_due(now)
            assert due is not None
            return due.astimezone(york).isoformat()

        try:
            await h.call("PUT", "/schedules/daily_mix", json=NEW_SESSION)
            await h.call(
                "PUT", "/schedules/library_sync", json={**NEW_SESSION, "days": [1]}
            )
            # Monday 6:30 in New York: next is Monday's send at 9, then Tuesday's
            # sync at 6; Monday's Prep at 3 has passed.
            assert await due_at(MONDAY_630) == f"{on(0)}T09:00:00-05:00"
            await h.call(
                "PUT", "/schedules/daily_mix", json={**NEW_SESSION, "send_time": None}
            )
            assert await due_at(MONDAY_630) == f"{on(1)}T06:00:00-05:00"
            # Sunday noon: Monday's Prep at 3 comes first.
            assert (
                await due_at(MONDAY_630 - timedelta(hours=18))
                == f"{on(0)}T03:00:00-05:00"
            )

            # The loop reads Postgres once, then sleeps without touching it,
            # until a save makes it read again.
            opened = 0
            real = scheduler.sessions

            def counting():
                nonlocal opened
                opened += 1
                return real()

            scheduler.sessions = counting
            loop = asyncio.create_task(scheduler.run_forever(lambda: None))
            await asyncio.sleep(0.5)
            first = opened
            assert first > 0
            await asyncio.sleep(0.5)
            assert opened == first
            scheduler.changed.set()
            await asyncio.sleep(0.5)
            assert opened > first
            loop.cancel()
            scheduler.sessions = real
        finally:
            for kind in ("daily_mix", "library_sync", "genre_tagging"):
                await h.call(
                    "PUT", f"/schedules/{kind}", json={**NEW_SESSION, "enabled": False}
                )

    run(scenario)
