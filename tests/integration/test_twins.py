"""Merging the albums a Library holds more than once (services/twins.py)."""

from datetime import UTC, date, datetime

from sqlalchemy import insert, select

from palinsesto.models.accounts import workspaces
from palinsesto.models.library import album_artists, albums, artists, service_links
from palinsesto.models.maestro import picks, proposals
from palinsesto.models.spin_sessions import spin_entries, spin_sessions
from palinsesto.services import twins
from tests.integration.test_desk_api import run


def test_merge_keeps_the_copy_with_history_and_moves_everything_onto_it():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        async with h.sessions() as db, db.begin():
            ws = await db.scalar(
                select(workspaces.c.id).where(workspaces.c.uuid == h.workspace)
            )
            vane = await db.scalar(
                insert(artists)
                .values(workspace_id=ws, name="Marisol Vane")
                .returning(artists.c.id)
            )

            async def album(title, tracks, spotify=None, **more):
                row = (
                    await db.execute(
                        insert(albums)
                        .values(
                            workspace_id=ws,
                            title=title,
                            released=date(2019, 5, 3),
                            tracks=tracks,
                            seconds=tracks * 240,
                            genre=more.pop("genre", "unsorted"),
                            **more,
                        )
                        .returning(albums.c.id, albums.c.uuid)
                    )
                ).one()
                await db.execute(
                    insert(album_artists).values(
                        album_id=row.id, artist_id=vane, position=0
                    )
                )
                if spotify:
                    await db.execute(
                        insert(service_links).values(
                            workspace_id=ws,
                            album_id=row.id,
                            service="spotify",
                            ref=f"spotify:album:{spotify}",
                            matched_by="import",
                        )
                    )
                return row

            # The plain copy came first and is in the open lineup; the deluxe
            # copy was played and rated, picked, and named in a proposal.
            plain = await album("Tidal Lamps", 10, "plain", note="Rainy days.")
            deluxe = await album(
                "Tidal Lamps (Deluxe Edition)", 14, "deluxe", genre="folk"
            )
            single = await album("Tidal Lamps", 1, "single")
            volume = await album("Tidal Lamps (Vol. 2)", 9, "volume")
            closed, open_ = (
                await db.execute(
                    insert(spin_sessions).returning(spin_sessions.c.id),
                    [
                        {
                            "workspace_id": ws,
                            "starts_on": date(2026, 12, 1),
                            "closed_at": datetime(2026, 12, 2, tzinfo=UTC),
                        },
                        {
                            "workspace_id": ws,
                            "starts_on": date(2026, 12, 20),
                            "closed_at": None,
                        },
                    ],
                )
            ).scalars()
            await db.execute(
                insert(spin_entries),
                [
                    {
                        "session_id": closed,
                        "album_id": deluxe.id,
                        "position": 0,
                        "lane": "manual",
                        "reason": "Added by hand.",
                        "stars": 5,
                        "note": "",
                    },
                    {
                        "session_id": closed,
                        "album_id": plain.id,
                        "position": 1,
                        "lane": "manual",
                        "reason": "Added by hand.",
                        "stars": None,
                        "note": "Side two.",
                    },
                    {
                        "session_id": open_,
                        "album_id": plain.id,
                        "position": 0,
                        "lane": "manual",
                        "reason": "Added by hand.",
                        "stars": None,
                        "note": "",
                    },
                ],
            )
            await db.execute(
                insert(picks).values(
                    workspace_id=ws,
                    album_id=plain.id,
                    reason="Synthetic.",
                    up_next=True,
                )
            )
            await db.execute(
                insert(proposals).values(
                    workspace_id=ws,
                    interface="trails",
                    tool="propose_pick",
                    input={"album_id": str(plain.uuid), "spotify_ref": None},
                    display={"title": "Tidal Lamps"},
                )
            )

            groups = await twins.find(db, ws)
            assert len(groups) == 1
            group = groups[0]
            assert group.cause == "edition"
            assert group.keep.id == deluxe.id
            assert [c.id for c in group.merge] == [plain.id]
            assert [c.id for c in group.short] == [single.id]
            await twins.merge(db, ws, group)

        desk = await h.call("GET", "/desk")
        titles = sorted(a["title"] for a in desk["albums"].values())
        assert titles == [
            "Tidal Lamps",
            "Tidal Lamps (Deluxe Edition)",
            "Tidal Lamps (Vol. 2)",
        ]
        assert str(single.uuid) in desk["albums"] and str(volume.uuid) in desk["albums"]
        kept = desk["albums"][str(deluxe.uuid)]
        assert (kept["genre"], kept["note"]) == ("folk", "Rainy days.")
        assert [x["ref"] for x in kept["links"]] == ["spotify:album:deluxe"]
        # Both copies were in the closed session: one entry, the stars and note kept.
        history, lineup = desk["spin_sessions"][0], desk["spin_sessions"][-1]
        assert [(e["album_id"], e["stars"], e["note"]) for e in history["entries"]] == [
            (str(deluxe.uuid), 5, "Side two.")
        ]
        assert [e["album_id"] for e in lineup["entries"]] == [str(deluxe.uuid)]
        async with h.sessions() as db:
            assert (
                await db.execute(
                    select(picks.c.album_id, picks.c.up_next).where(
                        picks.c.workspace_id == ws
                    )
                )
            ).all() == [(deluxe.id, True)]
            stored = await db.scalar(
                select(proposals.c.input).where(proposals.c.workspace_id == ws)
            )
        assert stored["album_id"] == str(deluxe.uuid)
        # Nothing is left to merge.
        async with h.sessions() as db:
            assert [g.merge for g in await twins.find(db, ws)] == [[]]

    run(scenario)
