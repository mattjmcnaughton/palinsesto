"""Static file serving for the frontend in production."""

from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"

# Path prefixes the backend owns. A request under one of these must never fall
# back to the SPA shell: a typo'd or retired API path has to answer with the
# JSON error envelope (`errors.error_response`), not `200` + HTML, or every
# client-side error handler sees a parse failure instead of the 404 it was
# written for.
BACKEND_PREFIXES = frozenset({"api", "auth", "healthz", "readyz", "p"})

# Vite names every file under assets/ by its content hash, so a URL never changes
# meaning and browsers may keep it for good. index.html still revalidates, so a
# deploy reaches the next page load.
IMMUTABLE = "public, max-age=31536000, immutable"


class SPAStaticFiles(StaticFiles):
    """Serve client-side routes while preserving API and missing-asset errors."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            response = await super().get_response(path, scope)
            if path.startswith("assets/") and response.status_code in (200, 304):
                response.headers["Cache-Control"] = IMMUTABLE
            return response
        except HTTPException as exc:
            if exc.status_code != 404 or not _is_spa_navigation(path, scope):
                raise
            return await super().get_response("index.html", scope)


def _is_spa_navigation(path: str, scope: Scope) -> bool:
    """Whether a miss on ``path`` should render the SPA shell.

    Deliberately narrow: only a document request for a route the client router
    could own. Everything else keeps the 404 it earned.
    """
    if scope.get("method") not in ("GET", "HEAD"):
        return False
    if path.split("/", 1)[0] in BACKEND_PREFIXES:
        return False
    # A missing *file* is a real 404. Falling back would answer a stale bundle
    # reference with `200` + HTML, turning an obvious failed request into a
    # blank page and a console parse error.
    return "." not in path.rsplit("/", 1)[-1]


def mount_frontend(app: FastAPI) -> None:
    """Mount the frontend static files if the dist directory exists.

    In production, the frontend is built to `web/frontend/dist/` and served
    as static files. In development, the frontend dev server runs separately.
    """
    if FRONTEND_DIST.is_dir():
        app.mount(
            "/",
            SPAStaticFiles(directory=str(FRONTEND_DIST), html=True),
            name="frontend",
        )
