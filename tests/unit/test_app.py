"""Check the application boundary shared by development and production."""

import pytest
from fastapi.testclient import TestClient

from palinsesto.app import create_app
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
