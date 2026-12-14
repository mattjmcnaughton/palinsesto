"""Flow checks, opener and closer pins, and Sequence, on real Postgres.

The Producer's side of Sequence is a pydantic-ai FunctionModel, so no request
leaves the process.
"""

import json

from pydantic_ai.messages import ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from sqlalchemy import update

from palinsesto.models.catalog import albums as album_table
from palinsesto.models.weeks import log_entries
from tests.integration.test_desk_api import run
from tests.integration.test_sources import library

GENRES = {
    "Tidal Lamps": "jazz",
    "Low Orbit": "jazz",
    "Night Ferry": "jazz",
    "Brass Weather": "rock",
    "Paper Harbour": "folk",
}


def lamps(checks):
    return {c["id"]: (c["ok"], c["value"]) for c in checks}


def numbered(messages):
    """The album lines the model was sent, as {n: title}."""
    text = next(
        p.content
        for m in messages
        for p in getattr(m, "parts", ())
        if isinstance(p, UserPromptPart)
    )
    rows = [json.loads(line) for line in text.splitlines() if line.startswith("{")]
    return {row["n"]: row["title"] for row in rows}


def model_answering(order_of):
    """A model that answers with order_of(the numbered titles) and counts calls."""
    calls = []

    def answer(messages, info):
        calls.append(numbered(messages))
        order = order_of(calls[-1])
        slots = [
            {"n": n, "energy": 1 + i % 5, "segue": "" if not i else f"Into {n}."}
            for i, n in enumerate(order)
        ]
        tool = info.output_tools[0].name
        return ModelResponse(parts=[ToolCallPart(tool, {"order": slots})])

    return FunctionModel(answer), calls


def test_flow_lamps_pins_and_a_sequenced_order():
    async def scenario(h):
        albums = await library(h)
        ids = {title: albums[title]["id"] for title in GENRES}
        for title, genre in GENRES.items():
            await h.call("PATCH", f"/albums/{ids[title]}", json={"genre": genre})
        for title in GENRES:
            desk = await h.call("POST", "/log/entries", json={"album_id": ids[title]})
        log = [e["album_id"] for e in desk["weeks"][-1]["entries"]]
        assert lamps(desk["flow"]) == {
            "run": (False, "Jazz, 1 to 3"),
            "opener": (False, "Not set"),
            "closer": (False, "Not set"),
        }

        # Without a model key (the harness runs the stub), the rules draft it.
        body = {"album_ids": log, "closer": ids["Low Orbit"]}
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "rules" and drafted["note"]
        order = [s["album_id"] for s in drafted["steps"]]
        assert sorted(order) == sorted(log) and order[-1] == ids["Low Orbit"]
        assert drafted["closer"] == ids["Low Orbit"]
        assert all(ok for ok, _ in lamps(drafted["flow"]).values())

        # The Producer drafts it in one request, with energy and segues.
        h.app.state.sequence_model, calls = model_answering(
            lambda titles: sorted(titles, reverse=True)
        )
        body = {"album_ids": log, "opener": log[-1], "closer": log[0]}
        drafted = await h.call("POST", "/sequence", json=body)
        assert len(calls) == 1 and len(calls[0]) == 5
        assert drafted["source"] == "producer" and drafted["note"] is None
        assert [s["album_id"] for s in drafted["steps"]] == log[::-1]
        assert drafted["steps"][0]["segue"] is None
        assert drafted["steps"][1] == {
            "album_id": log[3],
            "segue": "Into 4.",
            "energy": 2,
        }
        # Nothing changed until the owner applies it.
        desk = await h.call("GET", "/desk")
        assert [e["album_id"] for e in desk["weeks"][-1]["entries"]] == log

        # A draft that moves a pinned album falls back to the rules.
        h.app.state.sequence_model, calls = model_answering(sorted)
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "rules"
        assert drafted["steps"][0]["album_id"] == log[-1]
        assert drafted["steps"][-1]["album_id"] == log[0]

        # Albums outside the Library are refused.
        await h.call(
            "POST",
            "/sequence",
            json={"album_ids": [log[0], "00000000-0000-0000-0000-000000000000"]},
            status=422,
        )

        # Apply: the order and its pins in one write.
        order = [s["album_id"] for s in drafted["steps"]]
        applied = {"album_ids": order, "opener": order[0], "closer": order[-1]}
        desk = await h.call("PUT", "/log/order", json=applied)
        week = desk["weeks"][-1]
        assert [e["album_id"] for e in week["entries"]] == order
        assert (week["opener"], week["closer"]) == (order[0], order[-1])
        assert all(ok for ok, _ in lamps(desk["flow"]).values())

        # A stale order and an opener that is also the closer are refused.
        await h.call("PUT", "/log/order", json={"album_ids": order[1:]}, status=409)
        same = {**applied, "closer": order[0]}
        await h.call("PUT", "/log/order", json=same, status=422)

        # Moving the opener down lights its lamp red; pulling it clears the pin.
        desk = await h.call("POST", "/log/move", json={"album_id": order[0], "to": 2})
        assert lamps(desk["flow"])["opener"][0] is False
        desk = await h.call("DELETE", f"/log/entries/{order[0]}")
        assert desk["weeks"][-1]["opener"] is None
        assert lamps(desk["flow"])["opener"] == (False, "Not set")

    run(scenario)


def test_daily_mixes_keep_their_own_pins_and_lamps():
    async def scenario(h):
        albums = await library(h)
        ids = {title: albums[title]["id"] for title in GENRES}
        for title, genre in GENRES.items():
            await h.call("PATCH", f"/albums/{ids[title]}", json={"genre": genre})
        day = "2026-12-15"
        mix = [ids[t] for t in ("Brass Weather", "Tidal Lamps", "Paper Harbour")]
        body = {"album_ids": mix, "opener": mix[0], "closer": mix[-1]}
        desk = await h.call("PUT", f"/daily/{day}", json=body)
        assert desk["daily"][day]["opener"] == mix[0]
        assert all(ok for ok, _ in lamps(desk["daily"][day]["flow"]).values())

        # A save without pins keeps them; the closer leaving drops its pin.
        desk = await h.call("PUT", f"/daily/{day}", json={"album_ids": mix[:2]})
        assert desk["daily"][day]["opener"] == mix[0]
        assert desk["daily"][day]["closer"] is None
        assert lamps(desk["daily"][day]["flow"])["closer"] == (False, "Not set")

        # A pin must be in the order.
        bad = {"album_ids": mix[:2], "closer": mix[2]}
        await h.call("PUT", f"/daily/{day}", json=bad, status=422)
        # The weekly log has its own, untouched.
        assert (await h.call("GET", "/desk"))["flow"] == []

    run(scenario)


def test_sequence_keeps_a_feature_together_in_its_order():
    async def scenario(h):
        albums = await library(h)
        ids = {title: albums[title]["id"] for title in GENRES}
        for title in GENRES:
            desk = await h.call("POST", "/log/entries", json={"album_id": ids[title]})
        log = [e["album_id"] for e in desk["weeks"][-1]["entries"]]
        harbour = {ids["Paper Harbour"], ids["Tidal Lamps"]}
        block = [a for a in log if a in harbour]
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(log_entries)
                .where(
                    log_entries.c.album_id == album_table.c.id,
                    album_table.c.uuid.in_(harbour),
                )
                .values(feature="Harbour hour")
            )
        desk = await h.call("PUT", "/log/order", json={"album_ids": log})
        log = [e["album_id"] for e in desk["weeks"][-1]["entries"]]
        assert [e["feature"] for e in desk["weeks"][-1]["entries"]].count(
            "Harbour hour"
        ) == 2

        def together(order):
            at = order.index(block[0])
            return order[at : at + 2] == block

        # The rules keep the block whole.
        body = {"album_ids": log, "log": True}
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "rules"
        assert together([s["album_id"] for s in drafted["steps"]])

        # The model sees the Feature and keeps it: its draft stands.
        h.app.state.sequence_model, calls = model_answering(sorted)
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "producer"
        assert [s["album_id"] for s in drafted["steps"]] == log
        # A draft that reverses the block's albums falls back to the rules.
        h.app.state.sequence_model, calls = model_answering(
            lambda titles: sorted(titles, reverse=True)
        )
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "rules"
        assert together([s["album_id"] for s in drafted["steps"]])

    run(scenario)
