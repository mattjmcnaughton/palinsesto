"""Generate following the owner's guidance, on real Postgres.

The Producer's plan is a pydantic-ai FunctionModel, so no request leaves the
process; MusicBrainz and Spotify are the fakes. The Library holds every fake
Spotify album but Night Ferry, and Paper Harbour is the one worship album.
"""

import json

from pydantic_ai.messages import ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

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
        assert session["opener"] == ids["Paper Harbour"]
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

    run(scenario)
