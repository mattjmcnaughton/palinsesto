"""Schedules on real Postgres: automatic daily mixes, syncs and tagging.

The scheduler is driven with an explicit `now`, so no test waits for a clock.
"""

from datetime import UTC, datetime, timedelta

from palinsesto.models.connections import connections
from palinsesto.routers.schedules import schedules_for
from tests.fakes import spotify_server as spotify
from tests.integration.test_desk_api import run
from tests.integration.test_sources import library

# Monday 4 January 2027, 11:30 UTC: 6:30 a.m. in New York.
MONDAY_630 = datetime(2027, 1, 4, 11, 30, tzinfo=UTC)
MIX = {"enabled": True, "days": [0, 2, 4], "time": "06:00"}


def test_a_scheduled_mix_is_built_sequenced_and_sent_once():
    async def scenario(h):
        albums = await library(h)
        scheduler = schedules_for(h.app)
        listed = await h.call("GET", "/schedules")
        assert listed["time_zone"] == "America/New_York"
        assert [(s["kind"], s["enabled"]) for s in listed["schedules"]] == [
            ("daily_mix", False),
            ("library_sync", False),
            ("genre_tagging", False),
        ]
        await h.call(
            "PUT", "/schedules/daily_mix", status=422, json={**MIX, "days": []}
        )
        await h.call(
            "PUT", "/schedules/daily_mix", status=422, json={**MIX, "time": "6am"}
        )
        saved = await h.call("PUT", "/schedules/daily_mix", json=MIX)
        mix = saved["schedules"][0]
        assert mix["days"] == [0, 2, 4] and mix["time"] == "06:00"
        # Next run is the next Monday, Wednesday or Friday at 6 in New York.
        upcoming = datetime.fromisoformat(mix["next_run"])
        assert (upcoming.weekday(), upcoming.hour) in {(0, 6), (2, 6), (4, 6)}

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
            day = desk["daily"]["2027-01-04"]
            assert day["sent"] and day["sent"]["album_ids"] == day["album_ids"]
            assert len(day["album_ids"]) >= 2
            assert len(h.spotify.playlists) == before + 1
            # No artist twice in one mix.
            leads = [desk["albums"][i]["artist_ids"][0] for i in day["album_ids"]]
            assert len(leads) == len(set(leads))
            last = (await h.call("GET", "/schedules"))["schedules"][0]["last"]
            assert last["on"] == "2027-01-04" and last["outcome"] == "sent"
            assert last["detail"]["sequenced_by"] == "rules"  # the stub has no key
            assert last["detail"]["albums"] == len(day["album_ids"])

            # Wednesday's mix never repeats an album from Monday's.
            await scheduler.tick(MONDAY_630 + timedelta(days=2))
            desk = await h.run_jobs()
            wednesday = desk["daily"]["2027-01-06"]["album_ids"]
            assert not set(wednesday) & set(day["album_ids"])

            # A day the owner already sent by hand is kept as it is.
            await h.call("PUT", "/daily/2027-01-08", json={"album_ids": [tidal]})
            await h.call("POST", "/spotify/daily/2027-01-08")
            await scheduler.tick(MONDAY_630 + timedelta(days=4))
            desk = await h.run_jobs()
            assert desk["daily"]["2027-01-08"]["album_ids"] == [tidal]
            last = (await h.call("GET", "/schedules"))["schedules"][0]["last"]
            assert last["outcome"] == "kept"

            # Opt-in sync and tagging queue their jobs; without Spotify, a mix
            # and a sync are skipped with the reason, and tagging still runs.
            for kind in ("library_sync", "genre_tagging"):
                await h.call("PUT", f"/schedules/{kind}", json={**MIX, "days": [0]})
            async with h.sessions() as db, db.begin():
                await db.execute(
                    connections.update()
                    .where(connections.c.client_id == spotify.CLIENT_ID)
                    .values(state="error", error="invalid_grant")
                )
            await scheduler.tick(MONDAY_630 + timedelta(days=7))
            listed = {
                s["kind"]: s["last"]
                for s in (await h.call("GET", "/schedules"))["schedules"]
            }
            assert listed["daily_mix"]["outcome"] == "skipped"
            assert listed["daily_mix"]["error"] == "spotify_invalid_grant"
            assert listed["library_sync"]["outcome"] == "skipped"
            assert listed["genre_tagging"]["outcome"] == "started"
            desk = await h.run_jobs()
            assert desk["tagging"]["state"] == "succeeded"
        finally:
            # Other tests share the database and tick every Workspace.
            for kind in ("daily_mix", "library_sync", "genre_tagging"):
                await h.call(
                    "PUT", f"/schedules/{kind}", json={**MIX, "enabled": False}
                )

    run(scenario)
