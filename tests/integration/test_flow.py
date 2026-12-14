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


def sent_to(messages):
    """What the model was sent: {title: ref} for the lineup and crate, the
    lines that aren't albums, and each album's line by title."""
    text = next(
        p.content
        for m in messages
        for p in getattr(m, "parts", ())
        if isinstance(p, UserPromptPart)
    )
    rows = [json.loads(x) for x in text.splitlines() if x.startswith("{")]
    other = [x for x in text.splitlines() if not x.startswith("{")]
    return (
        {row["title"]: row["ref"] for row in rows},
        other,
        {r["title"]: r for r in rows},
    )


def test_refine_is_a_conversation_that_revises_or_explains_the_lineup():
    async def scenario(h):
        albums = await library(h)
        ids = {title: albums[title]["id"] for title in [*GENRES, "Saltmarsh"]}
        day = "2026-12-15"
        mix = [ids[t] for t in ("Brass Weather", "Tidal Lamps", "Paper Harbour")]
        pinned = {"opener": mix[0], "closer": mix[-1]}
        await h.call("PUT", f"/daily/{day}", json={"album_ids": mix, **pinned})
        tuned = {
            **dict.fromkeys(
                ("discovery", "variety", "album_length", "track_length"), 50
            ),
            **{"era": 20, "hours": 3, "guidance": "No vocals before noon."},
        }
        await h.call("PUT", "/mix-settings", json=tuned)
        # A kicked album is never offered.
        await h.call("PUT", f"/albums/{ids['Night Ferry']}/kick", json={})
        body = {"album_ids": mix, **pinned, "message": "  less  jazz\n"}

        # The harness runs the stub model, which can't hold a conversation.
        await h.call("POST", "/refine", json=body, status=409)

        sent, refs_sent = [], []

        def revise(messages, info):
            refs, other, _ = sent_to(messages)
            sent.append(other)
            refs_sent.append(refs)
            lineup = [refs["Brass Weather"], refs["Saltmarsh"], refs["Paper Harbour"]]
            notes = [
                {"ref": refs["Tidal Lamps"], "why": "Jazz,  as asked."},
                {"ref": refs["Saltmarsh"], "why": "Folk to replace it."},
            ]
            tool = info.output_tools[0].name
            args = {"reply": "Less  jazz.", "lineup": lineup, "notes": notes}
            return ModelResponse(parts=[ToolCallPart(tool, args)])

        h.app.state.refine_model = FunctionModel(revise)
        drafted = await h.call("POST", "/refine", json=body)
        # Tune and guidance reach the model, and the owner's words last.
        assert "Target length: 3 hours." in sent[0]
        assert "Release date: 20 of 100 (older; 0 older, 100 newer)." in sent[0]
        assert 'Guidance: "No vocals before noon."' in sent[0]
        assert sent[0][-1] == 'Owner: "less jazz"'
        assert "Night Ferry" not in refs_sent[0] and "Low Orbit" in refs_sent[0]
        new = [ids["Brass Weather"], ids["Saltmarsh"], ids["Paper Harbour"]]
        assert drafted["album_ids"] == new
        assert (drafted["opener"], drafted["closer"]) == (mix[0], mix[-1])
        assert drafted["reply"] == "Less jazz."
        assert drafted["changes"] == [
            {
                "album_id": ids["Saltmarsh"],
                "change": "added",
                "why": "Folk to replace it.",
            },
            {
                "album_id": ids["Tidal Lamps"],
                "change": "removed",
                "why": "Jazz, as asked.",
            },
        ]
        # Nothing changed until the owner applies it.
        desk = await h.call("GET", "/desk")
        assert desk["daily"][day]["album_ids"] == mix

        # Asking why answers without touching the lineup; the earlier turns
        # and each album's lane and reason go with it.
        def explain(messages, info):
            refs, other, rows = sent_to(messages)
            sent.append((other, rows))
            tool = info.output_tools[0].name
            args = {"reply": "It breaks the jazz run.", "lineup": None}
            return ModelResponse(parts=[ToolCallPart(tool, args)])

        h.app.state.refine_model = FunctionModel(explain)
        turn = {
            "album_ids": new,
            **pinned,
            "history": [
                {"role": "owner", "text": "less jazz"},
                {"role": "producer", "text": "Less jazz."},
            ],
            "message": "why Saltmarsh?",
        }
        answered = await h.call("POST", "/refine", json=turn)
        other, rows = sent[1]
        assert other[-3:] == [
            'Owner: "less jazz"',
            'Producer: "Less jazz."',
            'Owner: "why Saltmarsh?"',
        ]
        assert rows["Saltmarsh"]["ref"] == "L2"
        assert rows["Saltmarsh"]["lane"] and rows["Saltmarsh"]["reason"]
        assert answered["album_ids"] == new and answered["changes"] == []
        assert answered["reply"] == "It breaks the jazz run."

        # One album pulled to the top moved; the others kept their order.
        def top(messages, info):
            refs, _, _ = sent_to(messages)
            lineup = [refs["Paper Harbour"], refs["Brass Weather"], refs["Tidal Lamps"]]
            tool = info.output_tools[0].name
            args = {"reply": "Folk first.", "lineup": lineup}
            return ModelResponse(parts=[ToolCallPart(tool, args)])

        h.app.state.refine_model = FunctionModel(top)
        free = {"album_ids": mix, "message": "open with folk"}
        drafted = await h.call("POST", "/refine", json=free)
        assert drafted["changes"] == [
            {"album_id": ids["Paper Harbour"], "change": "moved", "why": None}
        ]

        # A pinned opener moved, or an album it wasn't given, is refused.
        await h.call("POST", "/refine", json=body, status=502)

        def unknown(messages, info):
            tool = info.output_tools[0].name
            args = {"reply": "", "lineup": ["L1", "C99"]}
            return ModelResponse(parts=[ToolCallPart(tool, args)])

        h.app.state.refine_model = FunctionModel(unknown)
        await h.call("POST", "/refine", json=free, status=502)
        await h.call("POST", "/refine", json={**free, "message": "  "}, status=422)

    run(scenario)
