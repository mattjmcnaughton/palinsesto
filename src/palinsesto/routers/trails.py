"""Trails from Heavy rotation: start and stop the job that drafts trail Picks.

The desk's `trails` reports its progress, and its `proposals` the drafted
Picks waiting in the Picks lane.
"""

from uuid import UUID

from fastapi import APIRouter, Request

from palinsesto.db import async_session
from palinsesto.routers.authentication import Session, Token
from palinsesto.routers.sources import sources_for
from palinsesto.routers.spotify import connection_for
from palinsesto.services import desk
from palinsesto.services.trails import Trails

router = APIRouter(tags=["trails"])
prefix = "/api/workspaces/{workspace_id}/trails"


def trails_for(app) -> Trails:
    state = app.state
    if getattr(state, "trails", None) is None:
        state.trails = Trails(
            getattr(state, "sessions", async_session),
            state.auth_settings,
            sources_for(app),
            connection_for(app),
        )
    return state.trails


@router.post(prefix, status_code=202)
async def follow(workspace_id: UUID, request: Request, session: Session, token: Token):
    """Queue Trails from Heavy rotation, or return the run in progress."""
    run, created = await trails_for(request.app).start(token, workspace_id)
    wake = getattr(request.app.state, "wake_jobs", None)
    if wake:
        wake()
    return {
        "job": {"id": str(run), "created": created},
        "desk": await desk.read(session, token, workspace_id),
    }


@router.delete(prefix)
async def stop(workspace_id: UUID, request: Request, session: Session, token: Token):
    """Stop following trails. Picks already drafted stay."""
    await trails_for(request.app).cancel(token, workspace_id)
    return await desk.read(session, token, workspace_id)
