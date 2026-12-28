"""The Maestro, API keys, the tool catalog over REST and MCP, and model keys.

Same harness as test_desk_api: real Postgres, synthetic sign-in, fake Spotify.
The Maestro runs on the stub model (services/stub_model.py), so every turn
calls real catalog tools without a network.
"""

import json
from uuid import UUID

import httpx
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select

from palinsesto.models.maestro import model_keys
from palinsesto.services import model_keys as model_key_service
from palinsesto.services.tools import RENAMED
from tests.integration.test_desk_api import CREDENTIALS, run


async def ready(h):
    """A signed-in owner with Spotify connected and a synced Library."""
    await h.provision()
    await h.sign_in()
    await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
    await h.connect_spotify()
    await h.call("POST", "/spotify/sync", status=202)
    return await h.run_jobs()


async def say(h, text, status=200):
    """Send one message and return its SSE events as (name, data) pairs."""
    response = await h.browser.post(
        h.path("/maestro/messages"), headers=h.headers, json={"content": text}
    )
    assert response.status_code == status, response.text
    if status != 200:
        return response.json()
    events = []
    for frame in response.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in frame.splitlines() if ": " in line)
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


def picks(desk):
    return {
        c["album_id"]: c["reason"] for c in desk["candidates"] if c["lane"] == "pick"
    }


def test_the_maestro_proposes_and_only_the_owner_applies():
    async def scenario(h):
        desk = await ready(h)
        events = await say(h, "Find me a pick for this week")
        names = [name for name, _ in events]
        assert names[-1] == "done", events
        assert ("tool", {"name": "propose_pick", "status": "done"}) in events
        [card] = [data for name, data in events if name == "proposal"]
        assert card["state"] == "pending"
        assert card["reason"] == "From your Library. Never played."
        # Drafting changed nothing.
        assert picks(await h.call("GET", "/desk")) == {}

        # The card survives a reload with the reply.
        talk = await h.call("GET", "/maestro/conversation")
        assert [m["role"] for m in talk["messages"]] == ["owner", "producer"]
        assert talk["messages"][1]["cards"][0]["id"] == card["id"]
        # The turn settled, so nothing is still waiting on it.
        assert talk["pending"] is None

        desk = await h.call("POST", f"/maestro/proposals/{card['id']}/apply")
        album = card["album_id"]
        assert picks(desk) == {album: "From your Library. Never played."}
        # A Pick keeps its lane and sourced reason on the lineup.
        desk = await h.call("POST", "/spin-session/entries", json={"album_id": album})
        entry = desk["spin_sessions"][-1]["entries"][-1]
        assert (entry["lane"], entry["reason"]) == (
            "pick",
            "From your Library. Never played.",
        )
        # Applying twice is refused; the pane no longer lists it.
        await h.call("POST", f"/maestro/proposals/{card['id']}/apply", status=409)
        assert (await h.call("GET", "/maestro"))["proposals"] == []
        # A tab opened before the rename still reaches it under /producer.
        assert (await h.call("GET", "/producer"))["proposals"] == []
        # Picks have no minimum: no check counts them.
        assert all("pick" not in c["label"].lower() for c in desk["checks"])

    run(scenario)


def test_memories_are_kept_only_after_approval():
    async def scenario(h):
        await ready(h)
        events = await say(h, "remember I love 70s dub")
        [memory] = [data for name, data in events if name == "memory"]
        assert memory["state"] == "proposed"
        listed = (await h.call("GET", "/maestro"))["memories"]
        assert [(m["text"], m["state"]) for m in listed] == [
            ("I love 70s dub", "proposed")
        ]
        kept = await h.call("POST", f"/maestro/memories/{memory['id']}/keep")
        assert kept["state"] == "kept"
        await h.call("POST", f"/maestro/memories/{memory['id']}/keep", status=409)
        # Read back through the tool catalog: approved memories are the owner's text.
        taste = json.loads(
            next(
                d["text"]
                for n, d in await say(h, "[tool read_taste {}]")
                if n == "delta"
            )
        )
        assert taste["memories"] == [{"owner_text": "I love 70s dub"}]
        assert taste["stats"]["window_weeks"] == 12
        assert {"tune", "history", "stats"} <= set(taste)
        assert {"five_star_albums", "blocked_artists"} <= set(taste["history"])
        assert {"played", "rules_held", "five_stars_due"} <= set(taste["stats"])
        forgotten = await h.call("POST", f"/maestro/memories/{memory['id']}/dismiss")
        assert forgotten["state"] == "dismissed"

    run(scenario)


def test_api_keys_reach_the_tool_catalog_over_rest_and_mcp_but_never_apply():
    async def scenario(h):
        await ready(h)
        made = await h.call_root(
            "POST", "/api/api-keys", status=201, json={"name": "Claude Code"}
        )
        token = made["token"]
        assert token.startswith("pal_")
        listed = await h.call_root("GET", "/api/api-keys")
        assert [k["name"] for k in listed] == ["Claude Code"]
        assert all("token" not in k for k in listed)

        agent = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=h.app),
            base_url=h.oidc.origin,
            headers={"Authorization": f"Bearer {token}"},
        )
        async with agent, h.app.state.mcp.serving():
            tools = (await agent.get("/api/tools")).json()["tools"]
            names = {t["name"] for t in tools}
            assert {"read_session", "propose_pick", "propose_memory"} <= names
            assert not any("key" in n or "apply" in n for n in names)

            found = await agent.post(
                "/api/tools/search_spotify", json={"query": "brass"}
            )
            ref = found.json()["albums"][0]["spotify_ref"]
            drafted = await agent.post(
                "/api/tools/propose_pick",
                json={"spotify_ref": ref, "reason": "#3 on a synthetic list."},
            )
            assert drafted.status_code == 200, drafted.text
            assert drafted.json()["proposed"] is True
            proposal = drafted.json()["proposal_id"]
            # A key is not a browser credential: it cannot apply its own draft.
            refused = await agent.post(h.path(f"/maestro/proposals/{proposal}/apply"))
            assert refused.status_code == 401
            bad = await agent.post("/api/tools/propose_pick", json={"reason": "x"})
            assert bad.status_code == 422

            mcp_headers = {"Accept": "application/json, text/event-stream"}
            listing = await agent.post(
                "/mcp",
                headers=mcp_headers,
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            assert listing.status_code == 200, listing.text
            assert listing.headers["cache-control"] == "no-store"
            mcp_tools = {t["name"] for t in listing.json()["result"]["tools"]}
            # MCP also lists the renamed tools' old names (see the test below).
            assert mcp_tools == names | set(RENAMED)
            called = await agent.post(
                "/mcp",
                headers=mcp_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "propose_memory",
                        "arguments": {"text": "Sundays lean quiet."},
                    },
                },
            )
            result = called.json()["result"]
            assert result["structuredContent"]["proposed"] is True
            # Browsers are refused at /mcp.
            browser = await agent.post(
                "/mcp", headers={**mcp_headers, "Origin": h.oidc.origin}, json={}
            )
            assert browser.status_code == 403

            # The owner sees both drafts and applies the Pick, importing it.
            pane = await h.call("GET", "/maestro")
            assert [p["interface"] for p in pane["proposals"]] == ["api"]
            assert [m["interface"] for m in pane["memories"]] == ["mcp"]
            desk = await h.call("POST", f"/maestro/proposals/{proposal}/apply")
            titles = {desk["albums"][a]["title"] for a in picks(desk)}
            assert titles == {"Brass Weather"}

            await h.call_root("DELETE", f"/api/api-keys/{made['id']}", status=204)
            assert (await agent.get("/api/tools")).status_code == 401
            revoked = await agent.post(
                "/mcp",
                headers=mcp_headers,
                json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            )
            assert revoked.status_code == 401

    run(scenario)


def test_renamed_tools_answer_under_their_old_names():
    async def scenario(h):
        await ready(h)
        made = await h.call_root(
            "POST", "/api/api-keys", status=201, json={"name": "Old agent"}
        )
        agent = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=h.app),
            base_url=h.oidc.origin,
            headers={"Authorization": f"Bearer {made['token']}"},
        )
        async with agent, h.app.state.mcp.serving():
            tools = (await agent.get("/api/tools")).json()["tools"]
            names = {t["name"] for t in tools}
            assert {"read_session", "read_history"} <= names
            assert not {"read_desk", "read_log_book"} & names

            for old, new in RENAMED.items():
                answer = await agent.post(f"/api/tools/{old}", json={})
                assert answer.status_code == 200, answer.text
                renamed = await agent.post(f"/api/tools/{new}", json={})
                assert answer.json() == renamed.json()
            session = (await agent.post("/api/tools/read_desk", json={})).json()
            assert {"lineup", "checks", "candidates"} <= set(session)

            mcp_headers = {"Accept": "application/json, text/event-stream"}

            async def mcp(method, params=None):
                body = {"jsonrpc": "2.0", "id": 1, "method": method}
                reply = await agent.post(
                    "/mcp", headers=mcp_headers, json={**body, "params": params or {}}
                )
                assert reply.status_code == 200, reply.text
                return reply.json()["result"]

            listed = {t["name"]: t for t in (await mcp("tools/list"))["tools"]}
            for old, new in RENAMED.items():
                assert new in listed[old]["description"]
                assert "15 January 2027" in listed[old]["description"]
                assert listed[old]["inputSchema"] == listed[new]["inputSchema"]
            called = await mcp("tools/call", {"name": "read_desk", "arguments": {}})
            assert called["structuredContent"] == session

    run(scenario)


def test_a_real_model_needs_the_users_own_provisioned_key():
    async def scenario(h):
        await ready(h)
        h.config.producer_model = "openai/gpt-6-luna"
        h.config.openrouter_management_key = SecretStr("sk-or-v1-management-synth")
        refused = await say(h, "hello", status=403)
        assert refused["detail"]["code"] == "model_key_required"

        secret = "sk-or-v1-" + "synthetic" * 6
        seen = []

        def openrouter(request: httpx.Request) -> httpx.Response:
            seen.append((request.method, request.url.path))
            if request.method == "POST":
                body = json.loads(request.content)
                assert body["limit"] == 5.0 and body["limit_reset"] == "weekly"
                return httpx.Response(
                    201, json={"key": secret, "data": {"hash": "h-synthetic"}}
                )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "usage_daily": 0.01,
                        "usage_monthly": 1.25,
                        "limit": 5,
                        "limit_remaining": 3.75,
                        "limit_reset": "weekly",
                    }
                },
            )

        transport = httpx.MockTransport(openrouter)
        session = await h.call("GET", "/maestro")
        assert session["model_key"] == {"state": "missing"}
        async with h.sessions() as db:
            from decimal import Decimal

            provisioned = await model_key_service.provision(
                db, h.workspace, Decimal(5), "weekly", h.config, transport
            )
        assert provisioned == {
            "hint": secret[-4:],
            "limit_usd": "5",
            "limit_reset": "weekly",
        }
        pane = await h.call("GET", "/maestro")
        assert pane["model_key"]["hint"] == secret[-4:]
        assert secret not in json.dumps(pane)
        async with h.sessions() as db:
            # Other tests' Users share the database: take this run's key.
            stored = (
                (
                    await db.execute(
                        select(model_keys).order_by(model_keys.c.id.desc()).limit(1)
                    )
                )
                .mappings()
                .one()
            )
        assert secret not in stored["ciphertext"]
        fernet = Fernet(h.config.connection_secret_key.get_secret_value())
        decrypted = fernet.decrypt(stored["ciphertext"])
        assert decrypted.decode() == secret

        h.app.state.openrouter_transport = transport
        spend = await h.call("GET", "/maestro/usage")
        assert (spend["usd_month"], spend["limit_usd"]) == (1.25, 5)

    run(scenario)


def test_the_sessions_brief_reaches_the_maestro_and_stays_with_it():
    async def scenario(h):
        desk = await ready(h)
        session_id = desk["open_spin_session_id"]
        desk = await h.call(
            "PUT",
            "/spin-session/brief",
            json={"brief": "  long drives,\n nothing after 1990 "},
        )
        assert desk["spin_sessions"][-1]["brief"] == "long drives, nothing after 1990"
        await h.call(
            "PUT", "/spin-session/brief", json={"brief": "x" * 201}, status=422
        )

        events = await say(h, "[tool read_session {}]")
        [reply] = [d["text"] for name, d in events if name == "delta"]
        assert json.loads(reply)["brief"] == {
            "owner_text": "long drives, nothing after 1990"
        }

        # Closing the session keeps its brief in the history; the next starts blank.
        album = desk["candidates"][0]["album_id"]
        await h.call("POST", "/spin-session/entries", json={"album_id": album})
        desk = await h.call("POST", "/spin-session/next")
        closed = next(w for w in desk["spin_sessions"] if w["id"] == session_id)
        assert closed["brief"] == "long drives, nothing after 1990"
        assert desk["spin_sessions"][-1]["brief"] == ""

    run(scenario)


def test_monday_prep_scans_drafts_and_only_proposes():
    async def scenario(h):
        from datetime import UTC, date, datetime, timedelta

        from palinsesto.repositories.desk import monday_of, today_in
        from palinsesto.routers.maestro import prep_for
        from tests.fakes import spotify_server

        desk = await ready(h)
        zone = (await h.browser.get("/api/auth/session")).json()["workspace"][
            "time_zone"
        ]
        today = today_in(zone, datetime.now(UTC))
        monday = monday_of(today)
        lamps = next(a for a in desk["albums"].values() if a["title"] == "Tidal Lamps")
        # Spotify dates Tidal Lamps by its 2026 reissue; MusicBrainz knows the
        # original, ten years ago on Wednesday.
        wednesday = monday + timedelta(days=2)
        h.sources.released["Tidal Lamps"] = wednesday.replace(
            year=wednesday.year - 10
        ).isoformat()
        # A new album by a Library artist, on MusicBrainz and Spotify.
        h.sources.extra.append(("Harbour Lights", ["Marisol Vane"], 100, []))
        h.sources.released["Harbour Lights"] = (today - timedelta(days=3)).isoformat()
        h.sources.extra.append(("Old Live Set", ["Marisol Vane"], 100, []))
        new = spotify_server.album_object(
            "Harbour Lights", ["Marisol Vane"], "2026-12-01", [300, 310], "0009"
        )
        h.spotify.albums[new["id"]] = new

        assert (await h.call("GET", "/maestro/prep"))["sheet"] is None
        await h.call("POST", "/maestro/prep", status=202)
        await h.run_jobs()
        sheet = (await h.call("GET", "/maestro/prep"))["sheet"]

        assert sheet["state"] == "ready", sheet
        assert sheet["starts_on"] == monday.isoformat()
        [release] = sheet["new_releases"]
        assert release["title"] == "Harbour Lights"
        assert release["spotify_ref"] == new["uri"]
        assert "favourites" in sheet and not {"currents", "gold"} & set(sheet)
        assert [a["album_id"] for a in sheet["anniversaries"]] == [lamps["id"]]
        assert sheet["anniversaries"][0]["years"] == 10
        assert sheet["anniversaries"][0]["day"] == wednesday.isoformat()
        # The stub model picks the first three options; this Library offers two:
        # the new release, then the anniversary.
        assert [p["title"] for p in sheet["picks"]] == ["Harbour Lights", "Tidal Lamps"]
        assert all(p["state"] == "pending" for p in sheet["picks"])
        assert sheet["cost_usd"] is None and sheet["error"] is None

        # Drafted Picks are ordinary Proposals: nothing changes until applied.
        assert picks(await h.call("GET", "/desk")) == {}
        pending = (await h.call("GET", "/maestro"))["proposals"]
        assert {p["id"] for p in pending} == {p["proposal_id"] for p in sheet["picks"]}
        first = sheet["picks"][0]["proposal_id"]
        desk = await h.call("POST", f"/maestro/proposals/{first}/apply")
        assert "From Prep, option 1." in picks(desk).values()
        sheet = (await h.call("GET", "/maestro/prep"))["sheet"]
        assert sheet["picks"][0]["state"] == "applied"

        # Preparing again never proposes an album already proposed or picked.
        await h.call("POST", "/maestro/prep", status=202)
        await h.run_jobs()
        again = (await h.call("GET", "/maestro/prep"))["sheet"]
        assert again["state"] == "ready" and again["picks"] == []
        # Applying imported Harbour Lights, so it is a Library album now.
        assert again["new_releases"] == []

        # The scheduler queues Monday's prep only for an owner with a model key,
        # once a week, from 3 a.m. in the Workspace's time zone. Other tests'
        # Workspaces share the database, so look only at this one's sheets.
        from palinsesto.models.accounts import workspaces
        from palinsesto.models.maestro import prep_sheets

        prep = prep_for(h.app)
        noon = datetime(2027, 1, 4, 12, tzinfo=UTC)  # a Monday

        async def queued():
            async with h.sessions() as db:
                return (
                    (
                        await db.execute(
                            select(prep_sheets.c.starts_on)
                            .join(
                                workspaces,
                                workspaces.c.id == prep_sheets.c.workspace_id,
                            )
                            .where(
                                workspaces.c.uuid == UUID(h.workspace),
                                prep_sheets.c.starts_on > monday,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )

        await prep.schedule(noon)
        assert await queued() == []
        async with h.sessions() as db, db.begin():
            owner = await db.scalar(
                select(workspaces.c.owner_id).where(
                    workspaces.c.uuid == UUID(h.workspace)
                )
            )
            await db.execute(
                model_keys.insert().values(
                    user_id=owner, ciphertext="x", hint="abcd", openrouter_hash="h"
                )
            )
        await prep.schedule(noon - timedelta(days=1))  # Sunday
        assert await queued() == []
        await prep.schedule(noon)
        await prep.schedule(noon + timedelta(hours=1))
        assert await queued() == [date(2027, 1, 4)]
        await h.run_jobs()  # leave no queued run for other tests' runners

    run(scenario)


def test_an_agent_proposes_an_album_for_every_session_this_week():
    async def scenario(h):
        await h.provision()
        await h.sign_in()
        await h.call("PUT", "/spotify/credentials", json=CREDENTIALS)
        await h.connect_spotify()
        h.spotify.saved = [h.spotify.by_title("Paper Harbour")["id"]]
        await h.call("POST", "/spotify/sync", status=202)
        desk = await h.run_jobs()
        harbour = next(iter(desk["albums"]))
        made = await h.call_root(
            "POST", "/api/api-keys", status=201, json={"name": "Synthetic agent"}
        )
        agent = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=h.app),
            base_url=h.oidc.origin,
            headers={"Authorization": f"Bearer {made['token']}"},
        )
        async with agent:
            # Night Ferry isn't in the Library: it is found, not added yet.
            week = {
                "title": "Night Ferry",
                "artist": "Calder Moss",
                "keep": "keep_all_week",
                "reason": "Every day this week",
            }
            drafted = await agent.post("/api/tools/propose_include", json=week)
            assert drafted.status_code == 200, drafted.text
            ferry = drafted.json()["proposal_id"]
            once = {"album_id": harbour, "keep": "must_include", "reason": "Next"}
            drafted = await agent.post("/api/tools/propose_include", json=once)
            assert drafted.status_code == 200, drafted.text
            nobody = {**week, "title": "Glass Choir", "artist": "Ivo Lantern"}
            missing = await agent.post("/api/tools/propose_include", json=nobody)
            assert missing.status_code == 404
            vague = await agent.post(
                "/api/tools/propose_include", json={**week, "artist": None}
            )
            assert vague.status_code == 422
            refused = await agent.post(h.path(f"/maestro/proposals/{ferry}/apply"))
            assert refused.status_code == 401
        desk = await h.call("GET", "/desk")
        assert [a["title"] for a in desk["albums"].values()] == ["Paper Harbour"]
        cards = {p["id"]: p for p in (await h.call("GET", "/maestro"))["proposals"]}
        assert (cards[ferry]["title"], cards[ferry]["keep"]) == (
            "Night Ferry",
            "keep_all_week",
        )
        # Applied by the owner, it joins the Library kept all week.
        desk = await h.call("POST", f"/maestro/proposals/{ferry}/apply")
        added = next(a for a in desk["albums"].values() if a["title"] == "Night Ferry")
        assert added["again"] == "week"
        other = next(p for p in cards if p != ferry)
        desk = await h.call("POST", f"/maestro/proposals/{other}/apply")
        assert desk["albums"][harbour]["again"] == "must"

    run(scenario)
