"""Order checks, row pins, and Sequence, on real Postgres.

The Maestro's side of Sequence is a pydantic-ai FunctionModel, so no request
leaves the process.
"""

import json
from decimal import Decimal

from pydantic_ai.messages import ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage
from sqlalchemy import update

from palinsesto.models.jobs import runs as job_runs
from palinsesto.models.library import albums as album_table
from palinsesto.models.spin_sessions import refine_turns, spin_entries, spin_sessions
from tests.integration.test_desk_api import run
from tests.integration.test_sources import library

GENRES = {
    "Tidal Lamps": "jazz",
    "Low Orbit": "jazz",
    "Night Ferry": "jazz",
    "Brass Weather": "rock",
    "Paper Harbour": "folk",
}


def results(checks):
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


def test_order_checks_pins_and_a_sequenced_order():
    async def scenario(h):
        albums = await library(h)
        ids = {title: albums[title]["id"] for title in GENRES}
        for title, genre in GENRES.items():
            await h.call("PATCH", f"/albums/{ids[title]}", json={"genre": genre})
        for title in GENRES:
            desk = await h.call(
                "POST", "/spin-session/entries", json={"album_id": ids[title]}
            )
        lineup = [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]]
        assert results(desk["order_checks"]) == {
            "run": (False, "Jazz, 1 to 3"),
        }

        # Without a model key (the harness runs the stub), it is drafted without
        # the Maestro.
        body = {"album_ids": lineup, "pinned": [ids["Low Orbit"]]}
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "rules"
        assert drafted["note"] == "Drafted without the Maestro."
        order = [s["album_id"] for s in drafted["steps"]]
        # Low Orbit is pinned, so it keeps its place.
        spot = lineup.index(ids["Low Orbit"])
        assert sorted(order) == sorted(lineup) and order[spot] == ids["Low Orbit"]
        assert drafted["pinned"] == [ids["Low Orbit"]]
        assert all(ok for ok, _ in results(drafted["order_checks"]).values())

        # The Maestro drafts it in one request, with energy and segues.
        h.app.state.sequence_model, calls = model_answering(
            lambda titles: sorted(titles, reverse=True)
        )
        # Reversing five albums leaves the pinned middle one in its place.
        body = {"album_ids": lineup, "pinned": [lineup[2]]}
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["pinned"] == [lineup[2]]
        assert len(calls) == 1 and len(calls[0]) == 5
        assert drafted["source"] == "maestro" and drafted["note"] is None
        assert [s["album_id"] for s in drafted["steps"]] == lineup[::-1]
        assert drafted["steps"][0]["segue"] is None
        assert drafted["steps"][1] == {
            "album_id": lineup[3],
            "segue": "Into 4.",
            "energy": 2,
        }
        # Nothing changed until the owner applies it.
        desk = await h.call("GET", "/desk")
        assert [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]] == lineup

        # A draft that moves a pinned album falls back; each pinned album
        # keeps the place it has in the order sent, last and middle alike.
        h.app.state.sequence_model, calls = model_answering(
            lambda titles: sorted(titles, reverse=True)
        )
        body = {"album_ids": lineup, "pinned": [lineup[1], lineup[-1]]}
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "rules"
        steps = [s["album_id"] for s in drafted["steps"]]
        assert steps[1] == lineup[1]
        assert steps[-1] == lineup[-1]

        # Albums outside the Library are refused.
        await h.call(
            "POST",
            "/sequence",
            json={"album_ids": [lineup[0], "00000000-0000-0000-0000-000000000000"]},
            status=422,
        )

        # Apply: the order and its pins in one write.
        order = [s["album_id"] for s in drafted["steps"]]
        applied = {"album_ids": order, "pinned": [order[2], order[-1]]}
        desk = await h.call("PUT", "/spin-session/order", json=applied)
        week = desk["spin_sessions"][-1]
        assert [e["album_id"] for e in week["entries"]] == order
        # Pinned albums read in lineup order.
        assert week["pinned"] == [order[2], order[-1]]
        assert all(ok for ok, _ in results(desk["order_checks"]).values())

        # A stale order and a pin outside the order are refused.
        await h.call(
            "PUT", "/spin-session/order", json={"album_ids": order[1:]}, status=409
        )
        outside = {**applied, "pinned": ["00000000-0000-0000-0000-000000000000"]}
        await h.call("PUT", "/spin-session/order", json=outside, status=422)

        # Moving a pinned album keeps it pinned; removing it clears the pin.
        desk = await h.call(
            "POST", "/spin-session/move", json={"album_id": order[2], "to": 0}
        )
        assert desk["spin_sessions"][-1]["pinned"] == [order[2], order[-1]]
        desk = await h.call("DELETE", f"/spin-session/entries/{order[2]}")
        assert desk["spin_sessions"][-1]["pinned"] == [order[-1]]

    run(scenario)


def test_a_lineup_keeps_its_pins_and_order_checks():
    async def scenario(h):
        albums = await library(h)
        ids = {title: albums[title]["id"] for title in GENRES}
        for title, genre in GENRES.items():
            await h.call("PATCH", f"/albums/{ids[title]}", json={"genre": genre})
        chosen = [ids[t] for t in ("Brass Weather", "Tidal Lamps", "Paper Harbour")]
        body = {"album_ids": chosen, "pinned": [chosen[-1], chosen[0]]}
        desk = await h.call("PUT", "/spin-session/lineup", json=body)
        assert desk["spin_sessions"][-1]["pinned"] == [chosen[0], chosen[-1]]
        assert all(ok for ok, _ in results(desk["order_checks"]).values())

        # A save without pins keeps them; an album leaving drops its pin.
        desk = await h.call(
            "PUT", "/spin-session/lineup", json={"album_ids": chosen[:2]}
        )
        assert desk["spin_sessions"][-1]["pinned"] == [chosen[0]]

        # A pin must be in the order, and an empty list unpins everything.
        bad = {"album_ids": chosen[:2], "pinned": [chosen[2]]}
        await h.call("PUT", "/spin-session/lineup", json=bad, status=422)
        none = {"album_ids": chosen[:2], "pinned": []}
        desk = await h.call("PUT", "/spin-session/lineup", json=none)
        assert desk["spin_sessions"][-1]["pinned"] == []

        # A legacy opener still stored in its column reads as pinned.
        async with h.sessions() as db, db.begin():
            await db.execute(update(spin_sessions).values(opener_album_id=chosen[1]))
        desk = await h.call("GET", "/desk")
        assert desk["spin_sessions"][-1]["pinned"] == [chosen[1]]

    run(scenario)


def test_sequence_keeps_a_feature_together_in_its_order():
    async def scenario(h):
        albums = await library(h)
        ids = {title: albums[title]["id"] for title in GENRES}
        for title in GENRES:
            desk = await h.call(
                "POST", "/spin-session/entries", json={"album_id": ids[title]}
            )
        lineup = [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]]
        harbour = {ids["Paper Harbour"], ids["Tidal Lamps"]}
        block = [a for a in lineup if a in harbour]
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(spin_entries)
                .where(
                    spin_entries.c.album_id == album_table.c.id,
                    album_table.c.uuid.in_(harbour),
                )
                .values(feature="Harbour hour")
            )
        desk = await h.call("PUT", "/spin-session/order", json={"album_ids": lineup})
        lineup = [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]]
        assert [e["feature"] for e in desk["spin_sessions"][-1]["entries"]].count(
            "Harbour hour"
        ) == 2

        def together(order):
            at = order.index(block[0])
            return order[at : at + 2] == block

        # A draft without the Maestro keeps the block whole.
        body = {"album_ids": lineup}
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "rules"
        assert together([s["album_id"] for s in drafted["steps"]])

        # The model sees the Feature and keeps it: its draft stands.
        h.app.state.sequence_model, calls = model_answering(sorted)
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "maestro"
        assert [s["album_id"] for s in drafted["steps"]] == lineup
        # A draft that reverses the block's albums falls back.
        h.app.state.sequence_model, calls = model_answering(
            lambda titles: sorted(titles, reverse=True)
        )
        drafted = await h.call("POST", "/sequence", json=body)
        assert drafted["source"] == "rules"
        assert together([s["album_id"] for s in drafted["steps"]])

    run(scenario)


def sent_to(messages):
    """What the model was sent: {title: ref} for the lineup and the Library
    albums offered, the lines that aren't albums, and each album's line by title."""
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
        chosen = [ids[t] for t in ("Brass Weather", "Tidal Lamps", "Paper Harbour")]
        pinned = {"pinned": [chosen[0], chosen[-1]]}
        await h.call(
            "PUT", "/spin-session/lineup", json={"album_ids": chosen, **pinned}
        )
        tuned = {
            **dict.fromkeys(
                ("discovery", "variety", "album_length", "track_length"), 50
            ),
            **{"era": 20, "hours": 3, "guidance": "No vocals before noon."},
        }
        await h.call("PUT", "/tune", json=tuned)
        # A kicked album is never offered.
        await h.call("PUT", f"/albums/{ids['Night Ferry']}/kick", json={})
        refine = "/spin-session/refine"

        # The harness runs the stub model, which can't hold a conversation.
        await h.call("POST", refine, json={"message": "less jazz"}, status=409)

        sent, refs_sent = [], []

        def revise(messages, info):
            refs, other, _ = sent_to(messages)
            sent.append(other)
            refs_sent.append(refs)
            lineup = [
                {"ref": refs["Brass Weather"]},
                {"ref": refs["Saltmarsh"], "why": "Folk to replace it."},
                {"ref": refs["Paper Harbour"]},
            ]
            removed = [{"ref": refs["Tidal Lamps"], "why": "Jazz,  as asked."}]
            tool = info.output_tools[0].name
            args = {"reply": "Less  jazz.", "lineup": lineup, "removed": removed}
            # OpenRouter reports what a request cost, which arrives as a Decimal.
            usage = RequestUsage(input_tokens=900, cost=Decimal("0.0012"))
            return ModelResponse(parts=[ToolCallPart(tool, args)], usage=usage)

        h.app.state.refine_model = FunctionModel(revise)
        asked = await h.call(
            "POST", refine, json={"message": "  less  jazz\n"}, status=202
        )
        # The reply is written pending and answered by a job run, so it
        # finishes with no browser waiting on it.
        assert [(t["role"], t["state"]) for t in asked["turns"]] == [
            ("owner", "done"),
            ("producer", "pending"),
        ]
        await h.call("POST", refine, json={"message": "more"}, status=409)
        await h.run_jobs()
        # Tune and guidance reach the model, and the owner's words last.
        assert "Target length: 3 hours." in sent[0]
        assert "Release date: 20 of 100 (older; 0 older, 100 newer)." in sent[0]
        assert 'Guidance: "No vocals before noon."' in sent[0]
        assert sent[0][-1] == 'Owner: "less jazz"'
        assert "Night Ferry" not in refs_sent[0] and "Low Orbit" in refs_sent[0]
        # Read again, as after a reload or on another device.
        talk = await h.call("GET", refine)
        owner, drafted = talk["turns"]
        assert owner["text"] == "less jazz"
        new = [ids["Brass Weather"], ids["Saltmarsh"], ids["Paper Harbour"]]
        assert drafted["state"] == "done" and drafted["album_ids"] == new
        assert drafted["base"]["album_ids"] == chosen
        assert drafted["pinned"] == sorted([chosen[0], chosen[-1]])
        assert drafted["text"] == "Less jazz."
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
        assert [e["album_id"] for e in desk["spin_sessions"][-1]["entries"]] == chosen

        # Asking why talks about the unused revision, with the earlier turns
        # and what they changed, and leaves it as it is.
        def explain(messages, info):
            refs, other, rows = sent_to(messages)
            sent.append((other, rows))
            tool = info.output_tools[0].name
            args = {"reply": "It breaks the jazz run.", "lineup": None}
            return ModelResponse(parts=[ToolCallPart(tool, args)])

        h.app.state.refine_model = FunctionModel(explain)
        await h.call("POST", refine, json={"message": "why Saltmarsh?"}, status=202)
        await h.run_jobs()
        other, rows = sent[1]
        assert other[-3:] == [
            'Owner: "less jazz"',
            'Maestro: "Less jazz. added Saltmarsh: Folk to replace it.'
            ' removed Tidal Lamps: Jazz, as asked."',
            'Owner: "why Saltmarsh?"',
        ]
        assert rows["Saltmarsh"]["ref"] == "L2"
        assert rows["Saltmarsh"]["lane"] and rows["Saltmarsh"]["reason"]
        answered = (await h.call("GET", refine))["turns"][-1]
        assert answered["album_ids"] == new and answered["changes"] == []
        assert answered["text"] == "It breaks the jazz run."

        # A reply that doesn't hold up fails safely, and the talk goes on.
        def unknown(messages, info):
            tool = info.output_tools[0].name
            args = {"reply": "", "lineup": []}
            return ModelResponse(parts=[ToolCallPart(tool, args)])

        h.app.state.refine_model = FunctionModel(unknown)
        await h.call("POST", refine, json={"message": "swap one"}, status=202)
        await h.run_jobs()
        failed = (await h.call("GET", refine))["turns"][-1]
        assert (failed["state"], failed["error"]) == ("failed", "refine_failed")

        # A reply cut off by a restart is picked up again when it is read.
        h.app.state.refine_model = FunctionModel(explain)
        await h.call("POST", refine, json={"message": "and the closer?"}, status=202)
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(job_runs)
                .where(job_runs.c.kind == "refine", job_runs.c.state == "queued")
                .values(state="failed", error_code="interrupted")
            )
        assert (await h.call("GET", refine))["turns"][-1]["state"] == "pending"
        await h.run_jobs()
        assert (await h.call("GET", refine))["turns"][-1]["state"] == "done"

        # Applied, the next turn starts from the lineup. One album moved to
        # the top moved; the others kept their order.
        def top(messages, info):
            refs, _, _ = sent_to(messages)
            lineup = [refs["Paper Harbour"], refs["Brass Weather"], refs["Saltmarsh"]]
            tool = info.output_tools[0].name
            args = {"reply": "Folk first.", "lineup": [{"ref": x} for x in lineup]}
            return ModelResponse(parts=[ToolCallPart(tool, args)])

        unpinned = {"album_ids": new, "pinned": []}
        await h.call("PUT", "/spin-session/lineup", json=unpinned)
        h.app.state.refine_model = FunctionModel(top)
        await h.call("POST", refine, json={"message": "open with folk"}, status=202)
        await h.run_jobs()
        moved = (await h.call("GET", refine))["turns"][-1]
        # The unused revision had other pins, so the next turn starts from
        # the lineup as it is.
        assert moved["base"] == unpinned
        assert moved["changes"] == [
            {"album_id": ids["Paper Harbour"], "change": "moved", "why": None}
        ]
        # Starting over clears the conversation.
        assert (await h.call("DELETE", refine))["turns"] == []
        await h.call("POST", refine, json={"message": "  "}, status=422)

        # Each turn works on the unused revision before it, however many.
        def rotate(messages, info):
            refs, _, _ = sent_to(messages)
            lineup = sorted(
                (r for r in refs.values() if r.startswith("L")), key=lambda r: r[1:]
            )
            tool = info.output_tools[0].name
            turned = lineup[-1:] + lineup[:-1]
            args = {"reply": "Turned.", "lineup": [{"ref": x} for x in turned]}
            return ModelResponse(parts=[ToolCallPart(tool, args)])

        h.app.state.refine_model = FunctionModel(rotate)
        for message in ("turn", "again", "once more"):
            await h.call("POST", refine, json={"message": message}, status=202)
            await h.run_jobs()
        revisions = (await h.call("GET", refine))["turns"][1::2]
        assert revisions[0]["base"]["album_ids"] == new
        for before, after in zip(revisions, revisions[1:], strict=False):
            assert after["base"]["album_ids"] == before["album_ids"]
        assert revisions[2]["album_ids"] == new

        # Pinning an album makes it another lineup, even with the same albums.
        pinned_now = {**unpinned, "pinned": [new[1]]}
        await h.call("DELETE", refine)
        await h.call("POST", refine, json={"message": "turn"}, status=202)
        await h.run_jobs()
        await h.call("PUT", "/spin-session/lineup", json=pinned_now)
        h.app.state.refine_model = FunctionModel(explain)
        await h.call("POST", refine, json={"message": "why?"}, status=202)
        await h.run_jobs()
        assert (await h.call("GET", refine))["turns"][-1]["base"] == pinned_now

        # A reply out of tries fails when it is read, in the same answer.
        await h.call("POST", refine, json={"message": "and now?"}, status=202)
        async with h.sessions() as db, db.begin():
            await db.execute(
                update(job_runs)
                .where(job_runs.c.kind == "refine", job_runs.c.state == "queued")
                .values(state="failed", error_code="interrupted")
            )
            await db.execute(
                update(refine_turns)
                .where(refine_turns.c.state == "pending")
                .values(draft=refine_turns.c.draft + {"attempts": 2})
            )
        last = (await h.call("GET", refine))["turns"][-1]
        assert (last["state"], last["error"]) == ("failed", "refine_failed")

        # A reply for a session closed meanwhile asks no model.
        asked = len(sent)
        await h.call("POST", refine, json={"message": "why?"}, status=202)
        await h.call("POST", "/spin-session/next")
        await h.run_jobs()
        assert len(sent) == asked
        assert (await h.call("GET", refine))["turns"] == []

    run(scenario)


def test_refine_sees_what_the_owner_took_out_by_hand():
    """As on 16 Dec: the owner applied a revision, deleted albums by hand and
    asked whether the Maestro saw it. It must be told, in every later turn,
    and not be offered those albums back first."""

    async def scenario(h):
        albums = await library(h)
        ids = {t: a["id"] for t, a in albums.items()}
        start = [ids[t] for t in ("Brass Weather", "Tidal Lamps", "Paper Harbour")]
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": start})
        await h.call("PUT", "/spin-session/brief", json={"brief": "busy week"})
        refine = "/spin-session/refine"
        sent = []

        def answer(messages, info):
            refs, other, _ = sent_to(messages)
            sent.append((refs, other))
            lineup = None
            if len(sent) == 1:
                lineup = [{"ref": refs[t]} for t in ("Brass Weather", "Tidal Lamps")]
                lineup.append({"ref": refs["Saltmarsh"], "why": "Folk."})
            body = {"reply": "Done.", "lineup": lineup}
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])

        h.app.state.refine_model = FunctionModel(answer)
        await h.call("POST", refine, json={"message": "swap the folk"}, status=202)
        await h.run_jobs()
        revised = (await h.call("GET", refine))["turns"][-1]["album_ids"]
        # Applied, then Tidal Lamps taken out by hand.
        kept = [a for a in revised if a != ids["Tidal Lamps"]]
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": kept})
        for message in ("see my changes?", "I deleted some stuff"):
            await h.call("POST", refine, json={"message": message}, status=202)
            await h.run_jobs()

        edited = "(The owner changed the lineup by hand: no longer in it: Tidal Lamps"
        _, first = sent[0]
        assert 'Brief for this session: "busy week"' in first
        assert not any(x.startswith(edited) for x in first)
        refs, second = sent[1]
        # Right before the owner's words, and not offered back.
        assert (
            second[-2].startswith(edited) and second[-1] == 'Owner: "see my changes?"'
        )
        assert "Tidal Lamps" not in refs
        # Still there a turn later, in its place in the conversation.
        refs, third = sent[2]
        assert third[-4].startswith(edited) and third[-3] == 'Owner: "see my changes?"'
        assert third[-1] == 'Owner: "I deleted some stuff"'
        assert "Tidal Lamps" not in refs

    run(scenario)


def test_refine_keeps_what_the_owner_names_across_turns():
    """The owner's own messages from a session that went wrong. The model
    named albums by title instead of their number, the ones it had dropped
    were no longer offered, and every one of them was reported missing."""

    async def scenario(h):
        albums = await library(h)
        ids = {t: a["id"] for t, a in albums.items()}
        start = [ids[t] for t in ("Brass Weather", "Tidal Lamps", "Paper Harbour")]
        lineup = [*start, ids["Saltmarsh"]]
        await h.call("PUT", "/spin-session/lineup", json={"album_ids": lineup})
        refine = "/spin-session/refine"
        rows_sent = []

        def first(messages, info):
            refs, _, rows = sent_to(messages)
            rows_sent.append(rows)
            body = {
                "reply": "Absolutely, Paper Harbour opens the day.",
                "lineup": [
                    {"ref": refs["Paper Harbour"], "why": "Worship first."},
                    {"ref": refs["Brass Weather"]},
                    {"ref": refs["Tidal Lamps"]},
                    {"artist": "Kygo", "title": "Cloud Nine", "why": "Tropical house."},
                ],
                "removed": [{"ref": refs["Saltmarsh"], "why": "Room for house."}],
                "opener": True,
            }
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])

        h.app.state.refine_model = FunctionModel(first)
        message = (
            "We need to start the day with worship album. I want more tropical house."
        )
        await h.call("POST", refine, json={"message": message}, status=202)
        await h.run_jobs()
        one = (await h.call("GET", refine))["turns"][-1]
        assert one["album_ids"][0] == ids["Paper Harbour"]
        assert ids["Saltmarsh"] not in one["album_ids"]
        assert one["text"].endswith("I couldn't add Cloud Nine by Kygo yet.")

        def second(messages, info):
            refs, _, rows = sent_to(messages)
            rows_sent.append(rows)
            # As the real model did: albums named by artist and title, one
            # of them dropped last turn and one still in the lineup.
            named = [
                {"artist": rows[t]["artist"], "title": t, "why": "As asked."}
                for t in ("Saltmarsh", "Brass Weather")
            ]
            body = {
                "reply": "Saltmarsh leads now.",
                "lineup": [*named, {"ref": refs["Paper Harbour"]}],
                "opener": True,
            }
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, body)])

        h.app.state.refine_model = FunctionModel(second)
        message = "Keep Saltmarsh as the lead in, and do less country."
        await h.call("POST", refine, json={"message": message}, status=202)
        await h.run_jobs()
        # The album dropped last turn is offered again, by its number.
        assert rows_sent[1]["Saltmarsh"]["ref"].startswith("C")
        two = (await h.call("GET", refine))["turns"][-1]
        assert two["state"] == "done", two
        assert two["album_ids"] == [
            ids["Saltmarsh"],
            ids["Brass Weather"],
            ids["Paper Harbour"],
        ]
        assert two["pinned"] == [ids["Saltmarsh"]]
        assert two["text"] == "Saltmarsh leads now."

    run(scenario)
