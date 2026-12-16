"""Tune: one place for the sliders, the limits and the guidance, which agents
can change only through a proposal the owner applies and can undo.

Same harness as test_maestro. Albums and wishes are synthetic.
"""

import json

import httpx
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from tests.integration.test_desk_api import run
from tests.integration.test_maestro import ready, say
from tests.integration.test_order import sent_to
from tests.integration.test_sources import library

SLIDERS = {
    "discovery": 50,
    "era": 50,
    "variety": 50,
    "album_length": 50,
    "track_length": 50,
    "hours": 4,
}


def tool(name, args):
    return f"[tool {name} {json.dumps(args)}]"


def test_one_save_writes_the_sliders_the_limits_and_the_guidance():
    async def scenario(h):
        await ready(h)
        rules = (await h.call("GET", "/desk"))["rules"]
        desk = await h.call(
            "PUT",
            "/tune",
            json={
                **SLIDERS,
                "guidance": "Quiet mornings.",
                "rules": {**rules, "max_hours": 9, "min_first_plays": 3},
            },
        )
        assert desk["tune"]["guidance"] == "Quiet mornings."
        assert (desk["rules"]["max_hours"], desk["rules"]["min_first_plays"]) == (9, 3)
        # Without limits, the limits stay.
        desk = await h.call("PUT", "/tune", json={**SLIDERS, "guidance": ""})
        assert desk["rules"]["max_hours"] == 9
        bad = {**rules, "min_hours": 9, "max_hours": 9}
        await h.call(
            "PUT", "/tune", json={**SLIDERS, "guidance": "", "rules": bad}, status=422
        )

    run(scenario)


def test_the_maestro_proposes_a_tune_change_the_owner_applies_and_undoes():
    async def scenario(h):
        await ready(h)
        await h.call("PUT", "/tune", json={**SLIDERS, "guidance": "- No vocals."})
        change = {
            "add_to_guidance": "- Open every session with a worship album.",
            "discovery": 80,
            "max_hours": 6,
            "min_five_star_albums": 2,
            "reason": "Asked for a worship opener",
        }
        events = await say(h, tool("propose_tune", change))
        [card] = [d for n, d in events if n == "proposal"]
        assert (card["tool"], card["state"]) == ("propose_tune", "pending")
        assert {c["key"]: (c["from"], c["to"]) for c in card["changes"]} == {
            "discovery": (50, 80),
            "max_hours": (8, 6),
            "min_five_star_albums": (1, 2),
            "guidance": (
                "- No vocals.",
                "- No vocals.\n- Open every session with a worship album.",
            ),
        }
        # Drafting changes nothing.
        desk = await h.call("GET", "/desk")
        assert desk["tune"]["discovery"] == 50

        desk = await h.call("POST", f"/maestro/proposals/{card['id']}/apply")
        assert desk["tune"]["discovery"] == 80
        assert desk["tune"]["guidance"].endswith("worship album.")
        assert (desk["rules"]["max_hours"], desk["rules"]["min_favourites"]) == (6, 2)
        # The agent reads back what it set.
        taste = json.loads(
            next(
                d["text"]
                for n, d in await say(h, tool("read_taste", {}))
                if n == "delta"
            )
        )
        assert taste["tune"]["min_five_star_albums"] == 2
        assert "worship" in taste["guidance"]["owner_text"]

        # The owner then moves discovery by hand; Undo leaves that alone.
        await h.call(
            "PUT",
            "/tune",
            json={**SLIDERS, "discovery": 30, "guidance": desk["tune"]["guidance"]},
        )
        desk = await h.call("POST", f"/maestro/proposals/{card['id']}/undo")
        assert desk["tune"]["discovery"] == 30
        assert desk["tune"]["guidance"] == "- No vocals."
        assert (desk["rules"]["max_hours"], desk["rules"]["min_favourites"]) == (8, 1)
        talk = await h.call("GET", "/maestro/conversation")
        assert talk["messages"][1]["cards"][0]["state"] == "pending"
        # Only an applied Tune change can be undone.
        await h.call("POST", f"/maestro/proposals/{card['id']}/undo", status=409)

        # A change that changes nothing is refused before it is drafted.
        same = tool("propose_tune", {"discovery": 30, "reason": "Same"})
        events = await say(h, same)
        assert ("tool", {"name": "propose_tune", "status": "failed"}) in events
        assert not [d for n, d in events if n == "proposal"]

    run(scenario)


def test_an_outside_agent_can_propose_tune_but_never_apply_it():
    async def scenario(h):
        await ready(h)
        made = await h.call_root(
            "POST", "/api/api-keys", status=201, json={"name": "Synthetic agent"}
        )
        agent = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=h.app),
            base_url=h.oidc.origin,
            headers={"Authorization": f"Bearer {made['token']}"},
        )
        async with agent:
            drafted = await agent.post(
                "/api/tools/propose_tune",
                json={"variety": 90, "reason": "More eclectic sessions"},
            )
            assert drafted.status_code == 200, drafted.text
            proposal = drafted.json()["proposal_id"]
            assert drafted.json()["changes"] == [
                {"key": "variety", "from": 50, "to": 90}
            ]
            refused = await agent.post(h.path(f"/maestro/proposals/{proposal}/apply"))
            assert refused.status_code == 401
            empty = await agent.post("/api/tools/propose_tune", json={"reason": "x y"})
            assert empty.status_code == 422
        desk = await h.call("POST", f"/maestro/proposals/{proposal}/apply")
        assert desk["tune"]["variety"] == 90

    run(scenario)


def test_refine_drafts_a_tune_card_without_a_new_lineup():
    async def scenario(h):
        albums = await library(h)
        chosen = [albums[t]["id"] for t in ("Brass Weather", "Paper Harbour")]
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": chosen})

        def answer(messages, info):
            refs, _, _ = sent_to(messages)
            args = {
                "reply": "I'll keep that for every session once you apply it.",
                "lineup": None,
                "tune": {
                    "add_to_guidance": "- Close with something slow.",
                    "reason": "A slow closer every session",
                },
            }
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

        h.app.state.refine_model = FunctionModel(answer)
        refine = "/spin-session/refine"
        await h.call("POST", refine, json={"message": "always end slow"}, status=202)
        await h.run_jobs()
        reply = (await h.call("GET", refine))["turns"][-1]
        assert reply["state"] == "done"
        card = reply["proposal"]
        assert (card["tool"], card["state"]) == ("propose_tune", "pending")
        # The lineup is the one it started from: nothing to apply there.
        assert reply["album_ids"] == reply["base"]["album_ids"] == chosen
        await h.call("POST", f"/maestro/proposals/{card['id']}/apply")
        reply = (await h.call("GET", refine))["turns"][-1]
        assert reply["proposal"]["state"] == "applied"
        desk = await h.call("GET", "/desk")
        assert desk["tune"]["guidance"] == "- Close with something slow."

    run(scenario)
