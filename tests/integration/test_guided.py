"""Generate following the owner's guidance, on real Postgres.

The Maestro's plan is a pydantic-ai FunctionModel, so no request leaves the
process; MusicBrainz and Spotify are the fakes. The Library holds every fake
Spotify album but Night Ferry, and Paper Harbour is the one worship album.
"""

import json
from datetime import UTC, datetime, timedelta

from pydantic_ai.messages import ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from sqlalchemy import update

from palinsesto.models.connections import connections
from tests.fakes.spotify_server import CATALOG
from tests.integration.test_desk_api import CREDENTIALS, run

GUIDANCE = (
    "Start the day with a worship album. Include some afrobeat in the second half."
)
TUNE = {
    "guidance": "",
    "discovery": 50,
    "era": 50,
    "variety": 50,
    "album_length": 50,
    "track_length": 50,
    "hours": 1,
}


def planner(calls):
    """Plays the worship album first and asks for two albums outside the
    Library: Night Ferry, which MusicBrainz and Spotify know, and Glass Choir,
    which nobody does."""

    def answer(messages, info):
        text = next(
            p.content
            for m in messages
            for p in getattr(m, "parts", ())
            if isinstance(p, UserPromptPart)
        )
        calls.append(text)
        rows = [json.loads(x) for x in text.splitlines() if x.startswith("{")]
        worship = next(r for r in rows if r["genre"] == "Praise and worship")
        # One more album, by an artist the worship album doesn't share.
        rest = [
            r["ref"]
            for r in rows
            if not set(r["artist"].split(", ")) & set(worship["artist"].split(", "))
        ][:1]
        lineup = [
            {"ref": worship["ref"], "why": "Starts the day with worship."},
            *({"ref": ref} for ref in rest),
            {"artist": "Ivo Lantern", "title": "Glass Choir", "why": "Invented."},
            {"artist": "Calder Moss", "title": "Night Ferry", "why": "Afrobeat late."},
        ]
        body = {"lineup": lineup, "opener": True, "closer": False}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])

    return FunctionModel(answer)


def test_generate_follows_the_guidance_and_finds_what_the_library_lacks():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        h.spotify.saved = [
            h.spotify.by_title(row[0])["id"]
            for row in CATALOG
            if row[0] != "Night Ferry"
        ]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ids = {a["title"]: a["id"] for a in desk["albums"].values()}
        await h.call(
            "PATCH",
            f"/albums/{ids['Paper Harbour']}",
            json={"genre": "praise-and-worship"},
        )
        calls: list[str] = []
        h.app.state.generate_model = planner(calls)

        # Without guidance or a brief, Generate asks no model.
        await h.call("PUT", "/tune", json=TUNE)
        desk = await h.call("POST", "/spin-session/generate")
        assert calls == [] and desk["spin_sessions"][-1]["entries"]
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": []})

        await h.call("PUT", "/tune", json={**TUNE, "guidance": GUIDANCE})
        desk = await h.call("POST", "/spin-session/generate")
        assert len(calls) == 1 and GUIDANCE in calls[0]
        titles = {a["id"]: a["title"] for a in desk["albums"].values()}
        session = desk["spin_sessions"][-1]
        lineup = [titles[e["album_id"]] for e in session["entries"]]
        # The worship album opens the day and is pinned there for Sequence.
        assert lineup[0] == "Paper Harbour"
        assert session["pinned"] == [ids["Paper Harbour"]]
        # Night Ferry came from outside the Library, confirmed on MusicBrainz
        # and linked to Spotify, in the place the plan gave it; the album no
        # database knows is left out.
        assert "Glass Choir" not in titles.values()
        ferry = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        assert {link["service"] for link in ferry["links"]} == {
            "musicbrainz",
            "spotify",
        }
        assert ferry["genre"] == "afrobeat"
        assert lineup.index("Night Ferry") == 2
        entry = next(e for e in session["entries"] if e["album_id"] == ferry["id"])
        assert entry["reason"] == "Afrobeat late."

        # Pressed again on the full lineup, Generate plans it anew: only the
        # pinned opener reaches the model as one to keep, and it stays first.
        desk = await h.call("POST", "/spin-session/generate")
        rows = [json.loads(x) for x in calls[1].splitlines() if x.startswith("{")]
        assert [r["title"] for r in rows if r.get("keep")] == ["Paper Harbour"]
        session = desk["spin_sessions"][-1]
        assert session["entries"][0]["album_id"] == ids["Paper Harbour"]
        assert session["pinned"] == [ids["Paper Harbour"]]

        # An album the owner pins in the middle keeps that place too.
        order = [e["album_id"] for e in session["entries"]]
        middle = order[len(order) // 2]
        pins = {"album_ids": order, "pinned": [order[0], middle]}
        await h.call("PUT", "/spin-session/lineup", json=pins)
        desk = await h.call("POST", "/spin-session/generate")
        after = [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]]
        assert after[0] == order[0] and after.index(middle) == order.index(middle)

    run(scenario)


def test_refine_talks_in_names_moves_the_worship_album_first_and_finds_a_style():
    """Matt's request: a worship album to start the day and more of a style
    the Library lacks. The Maestro answers in names, the revision opens with
    the worship album pinned, and the album it names from outside the
    Library is confirmed and added; one nobody knows is said to be missing."""

    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        h.spotify.saved = [
            h.spotify.by_title(row[0])["id"]
            for row in CATALOG
            if row[0] != "Night Ferry"
        ]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ids = {a["title"]: a["id"] for a in desk["albums"].values()}
        worship = ids["Paper Harbour"]
        await h.call(
            "PATCH", f"/albums/{worship}", json={"genre": "praise-and-worship"}
        )
        chosen = [ids["Brass Weather"], ids["Tidal Lamps"], worship]
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": chosen})

        def maestro(messages, info):
            text = next(
                p.content
                for m in messages
                for p in getattr(m, "parts", ())
                if isinstance(p, UserPromptPart)
            )
            lines = [json.loads(x) for x in text.splitlines() if x.startswith("{")]
            rows = {r["title"]: r["ref"] for r in lines}
            lineup = [
                {"ref": rows["Paper Harbour"], "why": "Worship to start the day."},
                {"ref": rows["Brass Weather"]},
                {"ref": rows["Tidal Lamps"]},
                {"artist": "Calder Moss", "title": "Night Ferry", "why": "Warm."},
                {"artist": "Ivo Lantern", "title": "Glass Choir", "why": "Bright."},
            ]
            body = {
                "reply": f"{rows['Paper Harbour']} opens the day now, and I added"
                " some tropical house.",
                "lineup": lineup,
                "opener": True,
            }
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])

        h.app.state.refine_model = FunctionModel(maestro)
        message = (
            "We need to start the day w/ a worship album. I want more tropical house."
        )
        await h.call(
            "POST", "/spin-session/refine", json={"message": message}, status=202
        )
        await h.run_jobs()
        reply = (await h.call("GET", "/spin-session/refine"))["turns"][-1]
        assert reply["state"] == "done", reply
        assert reply["text"].startswith("Paper Harbour opens the day now")
        assert "I couldn't add Glass Choir by Ivo Lantern yet." in reply["text"]
        desk = await h.call("GET", "/desk")
        found = {a["title"]: a["id"] for a in desk["albums"].values()}["Night Ferry"]
        assert reply["album_ids"] == [
            worship,
            ids["Brass Weather"],
            ids["Tidal Lamps"],
            found,
        ]
        assert reply["pinned"] == [worship]
        assert {"album_id": found, "change": "added", "why": "Warm."} in reply[
            "changes"
        ]
        # Applying it, as the button does, puts it in the lineup.
        desk = await h.call(
            "PUT",
            "/spin-session/lineup",
            json={k: reply[k] for k in ("album_ids", "pinned")},
        )
        current = desk["spin_sessions"][-1]
        assert [e["album_id"] for e in current["entries"]] == reply["album_ids"]
        assert current["pinned"] == [worship]

    run(scenario)


def test_refine_adds_what_musicbrainz_confirms_while_spotify_refuses():
    """Spotify refuses the app for hours. An album the owner asks for is
    still confirmed on MusicBrainz and added; Send links it once Spotify
    answers, so the playlist has it."""

    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        h.spotify.saved = [
            h.spotify.by_title(row[0])["id"]
            for row in CATALOG
            if row[0] != "Night Ferry"
        ]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ids = {a["title"]: a["id"] for a in desk["albums"].values()}
        chosen = [ids["Brass Weather"], ids["Tidal Lamps"]]
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": chosen})
        later = datetime.now(UTC) + timedelta(hours=10)
        async with h.sessions() as db, db.begin():
            await db.execute(update(connections).values(blocked_until=later))
        h.spotify.calls.clear()

        def maestro(messages, info):
            text = next(
                p.content
                for m in messages
                for p in getattr(m, "parts", ())
                if isinstance(p, UserPromptPart)
            )
            lines = [json.loads(x) for x in text.splitlines() if x.startswith("{")]
            rows = {r["title"]: r["ref"] for r in lines}
            lineup = [
                {"ref": rows["Brass Weather"]},
                {"ref": rows["Tidal Lamps"]},
                {"artist": "Calder Moss", "title": "Night Ferry", "why": "Warm."},
            ]
            body = {"reply": "Night Ferry closes it.", "lineup": lineup}
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])

        h.app.state.refine_model = FunctionModel(maestro)
        message = "I want more tropical house."
        await h.call(
            "POST", "/spin-session/refine", json={"message": message}, status=202
        )
        await h.run_jobs()
        reply = (await h.call("GET", "/spin-session/refine"))["turns"][-1]
        assert reply["state"] == "done", reply
        assert reply["text"] == "Night Ferry closes it."
        assert not h.spotify.calls, h.spotify.calls
        desk = await h.call("GET", "/desk")
        ferry = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        assert [x["service"] for x in ferry["links"]] == ["musicbrainz"]
        assert reply["album_ids"] == [*chosen, ferry["id"]]
        await h.call(
            "PUT",
            "/spin-session/lineup",
            json={k: reply[k] for k in ("album_ids", "pinned")},
        )

        # Spotify answers again: Send links it first, and the playlist has it.
        async with h.sessions() as db, db.begin():
            await db.execute(update(connections).values(blocked_until=None))
        desk = await h.call("POST", "/spotify/send")
        assert desk["spin_sessions"][-1]["sent"]["album_ids"] == reply["album_ids"]
        ferry = desk["albums"][ferry["id"]]
        assert {x["service"] for x in ferry["links"]} == {"musicbrainz", "spotify"}

    run(scenario)


def test_send_leaves_out_what_spotify_cant_link_and_still_sends():
    """An album MusicBrainz added that Spotify's search misses, then a manual
    cap with no room for linking: each Send fills one playlist with the
    linked albums and names the one it left out."""

    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        h.spotify.saved = [
            h.spotify.by_title(row[0])["id"]
            for row in CATALOG
            if row[0] != "Night Ferry"
        ]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        ids = {a["title"]: a["id"] for a in desk["albums"].values()}
        chosen = [ids["Brass Weather"], ids["Tidal Lamps"]]
        # Spotify's search won't find Night Ferry; MusicBrainz will.
        ferry_on_spotify = h.spotify.by_title("Night Ferry")
        h.spotify.albums.pop(ferry_on_spotify["id"])

        def maestro(messages, info):
            text = next(
                p.content
                for m in messages
                for p in getattr(m, "parts", ())
                if isinstance(p, UserPromptPart)
            )
            lines = [json.loads(x) for x in text.splitlines() if x.startswith("{")]
            rows = {r["title"]: r["ref"] for r in lines}
            lineup = [
                {"ref": rows["Brass Weather"]},
                {"artist": "Calder Moss", "title": "Night Ferry", "why": "Warm."},
                {"ref": rows["Tidal Lamps"]},
            ]
            body = {"reply": "Night Ferry in the middle.", "lineup": lineup}
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])

        await h.call("PUT", "/spin-session/lineup", json={"album_ids": chosen})
        h.app.state.refine_model = FunctionModel(maestro)
        await h.call(
            "POST", "/spin-session/refine", json={"message": "more"}, status=202
        )
        await h.run_jobs()
        reply = (await h.call("GET", "/spin-session/refine"))["turns"][-1]
        ferry = reply["album_ids"][1]
        await h.call(
            "PUT", "/spin-session/lineup", json={"album_ids": reply["album_ids"]}
        )
        playlists = len(h.spotify.playlists)

        desk = await h.call("POST", "/spotify/send")
        sent = desk["spin_sessions"][-1]["sent"]
        assert sent["album_ids"] == chosen
        assert (sent["left_out"], sent["left_out_ids"]) == (1, [ferry])
        playlist = h.spotify.playlists[sent["playlist_ref"].rsplit(":", 1)[-1]]
        assert len(playlist["items"]) == sent["tracks"] == 3 + 4
        assert len(h.spotify.playlists) == playlists + 1
        # The album stays in the lineup for a later Send.
        lineup = [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]]
        assert lineup == reply["album_ids"]

        # Spotify has it now, but the manual cap has no room to link it
        # beside the Send itself: the Send still goes out without it.
        h.spotify.albums[ferry_on_spotify["id"]] = ferry_on_spotify
        hour = datetime.now(UTC).strftime("%Y-%m-%dT%H")
        async with h.sessions() as db, db.begin():
            await db.execute(update(connections).values(spent={"manual": {hour: 92}}))
        await h.call("PUT", "/spin-session/finalize", json={"final": False})
        h.spotify.calls.clear()
        desk = await h.call("POST", "/spotify/send")
        again = desk["spin_sessions"][-1]["sent"]
        assert not [p for p in h.spotify.calls if p == "/search"], h.spotify.calls
        assert again["playlist_ref"] == sent["playlist_ref"]
        assert again["left_out_ids"] == [ferry]
        assert len(h.spotify.playlists) == playlists + 1

        # With room, the next Send links it and the playlist has it.
        async with h.sessions() as db, db.begin():
            await db.execute(update(connections).values(spent={}))
        desk = await h.call("POST", "/spotify/send")
        last = desk["spin_sessions"][-1]["sent"]
        assert last["album_ids"] == reply["album_ids"]
        assert (last["left_out"], last["left_out_ids"]) == (0, [])

    run(scenario)
