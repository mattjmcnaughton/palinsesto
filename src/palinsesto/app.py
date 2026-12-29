"""FastAPI application factory."""

import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from palinsesto.config import settings
from palinsesto.db import async_session
from palinsesto.logging import configure_logging
from palinsesto.mcp_server import LazyMCP, MountMCP
from palinsesto.oidc import OIDCProvider
from palinsesto.routers import (
    access_requests,
    browser_auth,
    desk,
    discover,
    health,
    maestro,
    profile,
    schedules,
    sources,
    spotify,
    trails,
)
from palinsesto.services import access_requests as access_inbox
from palinsesto.services import profile as public_profile
from palinsesto.services.access import RejectionError
from palinsesto.services.discover import KIND as DISCOVER_KIND
from palinsesto.services.jobs import JobRunner
from palinsesto.services.prep import PREP_KIND
from palinsesto.services.refine import KIND as REFINE_KIND
from palinsesto.services.refine import refine_for
from palinsesto.services.schedules import GENERATE_KIND, SEND_KIND
from palinsesto.services.sources import TAG_KIND, tag_step
from palinsesto.services.spotify import SYNC_KIND, sync_step
from palinsesto.services.trails import KIND as TRAILS_KIND
from palinsesto.services.trails import trail_step
from palinsesto.web.serve import mount_frontend


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler; runs background jobs until shutdown."""
    configure_logging()
    sessions = getattr(app.state, "sessions", async_session)
    handlers = {
        SYNC_KIND: sync_step(
            spotify.connection_for(app),
            musicbrainz=sources.sources_for(app).musicbrainz,
        ),
        TAG_KIND: tag_step(sources.sources_for(app)),
        TRAILS_KIND: trail_step(
            trails.trails_for(app),
            getattr(app.state, "sources_busy_pause", 20.0),
        ),
        PREP_KIND: maestro.prep_for(app).step_handler(),
        GENERATE_KIND: schedules.schedules_for(app).generate_step(),
        SEND_KIND: schedules.schedules_for(app).send_step(),
        DISCOVER_KIND: discover.discover_for(app).step_handler(),
        REFINE_KIND: refine_for(app).step_handler(),
    }
    runner = JobRunner(app.state.auth_settings, sessions, handlers)
    await runner.start()
    app.state.wake_jobs = runner.wake
    # The server listens before this finishes: a Box deploy gives a new
    # release about 10 seconds to listen, and Neon can take seconds to wake.
    started = asyncio.create_task(start_up(app, sessions))
    # Starts due schedules and Monday's Prep; the runner does the work.
    schedule = asyncio.create_task(
        schedules.schedules_for(app).run_forever(runner.wake)
    )
    try:
        async with app.state.mcp.serving():
            yield
    finally:
        schedule.cancel()
        started.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await started
        app.state.wake_jobs = None
        await runner.stop()
        # A deploy replaces the release folder, inbox file and all.
        await save_access_requests(app, sessions)


async def start_up(app: FastAPI, sessions) -> None:
    """Once per start, while the runner's first pass wakes the database anyway."""
    # Public pages that are on; visitors read only files.
    try:
        await public_profile.publish_all(sessions)
    except Exception:
        structlog.get_logger(__name__).warning("public_profiles_unpublished")
    await save_access_requests(app, sessions)


async def save_access_requests(app: FastAPI, sessions) -> None:
    """Move waiting Request access emails into the database, if there are any."""
    try:
        await access_inbox.flush(
            sessions, Path(app.state.auth_settings.access_request_inbox)
        )
    except Exception:
        structlog.get_logger(__name__).warning("access_requests_unsaved")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="palinsesto",
        description=(
            "Plans sessions of whole albums and sends each to Spotify as a playlist."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )

    app.state.auth_settings = settings
    app.state.oidc_provider = OIDCProvider(settings)
    app.state.wake_jobs = None

    # The desk response carries the whole Library and history (about 600 KB
    # after three years) on every read and write; gzip cuts it about sixfold, and
    # the script threefold. It holds no secret: the CSRF token travels only in
    # the small session response, below the minimum size.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.middleware("http")
    async def private_api_responses(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(RejectionError)
    async def rejected(_request, error):
        return JSONResponse(
            status_code=error.status,
            content={"detail": {"code": error.code, "message": error.message}},
            headers={"Cache-Control": "no-store"},
        )

    @app.exception_handler(SQLAlchemyError)
    async def database_failure(_request, _error):
        # Never echo bind parameters; they can hold notes and secrets.
        return JSONResponse(
            status_code=503,
            content={
                "detail": {
                    "code": "storage_unavailable",
                    "message": "The change was not saved. Try again.",
                }
            },
        )

    app.include_router(browser_auth.router)
    app.include_router(access_requests.router)
    app.include_router(health.router)
    app.include_router(desk.router)
    app.include_router(spotify.router)
    app.include_router(maestro.router)
    app.include_router(schedules.router)
    app.include_router(sources.router)
    app.include_router(trails.router)
    app.include_router(discover.router)
    app.include_router(profile.router)

    # MCP at /mcp, dispatched before routing so the SPA never answers it.
    # Factories read app state on each call, so tests can swap the database.
    app.state.mcp = LazyMCP(
        lambda: getattr(app.state, "sessions", async_session),
        lambda: spotify.connection_for(app),
        lambda: sources.sources_for(app),
    )
    app.add_middleware(MountMCP, mcp=app.state.mcp)

    # Mount frontend static files (only serves if dist/ exists)
    mount_frontend(app)

    return app


app = create_app()
