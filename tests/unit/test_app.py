"""Check the application boundary shared by development and production."""

import asyncio
import subprocess
import sys
import threading
from collections import deque

import pytest
from fastapi.testclient import TestClient

from palinsesto.app import create_app
from palinsesto.db import get_session
from palinsesto.services import access_requests
from palinsesto.services import profile as public_profile
from palinsesto.web import serve


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<h1>Palinsesto</h1>")
    monkeypatch.setattr(serve, "FRONTEND_DIST", tmp_path)
    with TestClient(create_app()) as client:
        yield client


def test_liveness_is_available_with_frontend_mounted(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_the_server_answers_before_start_up_work_reaches_the_database(monkeypatch):
    # A Box deploy waits about 10 seconds for the port, and Neon can take
    # seconds to wake, so publishing pages must not hold up listening.
    answered, timed_out = threading.Event(), []

    async def slow_database(_sessions):
        if not await asyncio.to_thread(answered.wait, 5):
            timed_out.append(True)

    monkeypatch.setattr(public_profile, "publish_all", slow_database)
    with TestClient(create_app()) as client:
        assert client.get("/healthz").status_code == 200
        answered.set()
    assert not timed_out


def test_starting_the_app_leaves_the_maestro_unloaded():
    # pydantic_ai is about a second of every cold start; load it on first use.
    code = "import sys, palinsesto.app; print('pydantic_ai' in sys.modules)"
    loaded = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert loaded.stdout.strip() == "False"


@pytest.mark.parametrize("path", ["/", "/plan/review"])
def test_frontend_navigation_serves_the_app(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.text == "<h1>Palinsesto</h1>"


@pytest.mark.parametrize("path", ["/api/missing", "/assets/missing.js"])
def test_missing_api_and_assets_do_not_return_the_app(client, path):
    assert client.get(path).status_code == 404


def test_hashed_assets_are_cached_for_good_and_compressed(client, tmp_path):
    script = "console.log('palinsesto');" * 200
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-Ab12.js").write_text(script)

    packed = client.get("/assets/index-Ab12.js", headers={"Accept-Encoding": "gzip"})
    assert packed.status_code == 200
    assert packed.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert packed.headers["content-encoding"] == "gzip"
    assert int(packed.headers["content-length"]) < len(script) / 10
    assert packed.text == script

    # The page revalidates so a deploy reaches the next load; a missing asset and
    # the API are never kept.
    assert "immutable" not in client.get("/").headers.get("cache-control", "")
    assert "cache-control" not in client.get("/assets/missing.js").headers
    assert client.get("/api/missing").headers["cache-control"] == "no-store"


def test_signed_out_visits_and_access_requests_never_open_the_database(
    client, tmp_path, monkeypatch
):
    class NoDatabase:
        def __getattr__(self, name):
            raise AssertionError("opened the database")

    async def no_database():
        yield NoDatabase()

    client.app.dependency_overrides[get_session] = no_database
    inbox = tmp_path / "requests.jsonl"
    client.app.state.auth_settings = client.app.state.auth_settings.model_copy(
        update={"access_request_inbox": str(inbox), "access_requests_per_hour": 2}
    )
    monkeypatch.setattr(access_requests, "accepted", deque())

    assert client.get("/").status_code == 200
    assert client.get("/api/auth/session").status_code == 401

    def ask(email, **extra):
        return client.post("/api/access-requests", json={"email": email, **extra})

    # The same answer for new, repeated and trapped requests.
    for email in ("Visitor-A@Example.TEST", " visitor-a@example.test "):
        assert ask(email).json() == {"requested": True}
    assert ask("bot@example.test", website="https://spam.test").status_code == 202
    assert ask("visitor-b@example.test").status_code == 202
    # Past the hourly cap a new email is refused, but a repeat is answered as before.
    refused = ask("visitor-c@example.test")
    assert refused.status_code == 429
    assert refused.json()["detail"]["code"] == "too_many_requests"
    assert ask("visitor-b@example.test").status_code == 202
    assert ask("not an email").status_code == 422
    assert access_requests.waiting(inbox) == [
        "visitor-a@example.test",
        "visitor-b@example.test",
    ]
