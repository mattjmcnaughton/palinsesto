"""Discover: the waiting albums, finding more, and the owner's marks.

Browser only, like the Producer pane: an API key can't read or mark them.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from palinsesto.db import async_session
from palinsesto.routers.authentication import Token
from palinsesto.routers.sources import sources_for
from palinsesto.routers.spotify import connection_for
from palinsesto.services.discover import GUIDANCE_CHARS, Discover

router = APIRouter(tags=["discover"])
prefix = "/api/workspaces/{workspace_id}/discover"


class Decision(BaseModel):
    decision: Literal["interested", "passed"]


class Guidance(BaseModel):
    guidance: str = Field(max_length=GUIDANCE_CHARS)


def discover_for(app) -> Discover:
    state = app.state
    if getattr(state, "discover", None) is None:
        state.discover = Discover(
            getattr(state, "sessions", async_session),
            state.auth_settings,
            lambda: sources_for(app),
            lambda: connection_for(app),
        )
    return state.discover


@router.get(prefix)
async def read(workspace_id: UUID, request: Request, token: Token):
    return await discover_for(request.app).read(token, workspace_id)


@router.post(prefix, status_code=202)
async def find(workspace_id: UUID, request: Request, token: Token):
    """Find more albums, or return the run in progress."""
    discover = discover_for(request.app)
    await discover.start(token, workspace_id)
    wake = getattr(request.app.state, "wake_jobs", None)
    if wake:
        wake()
    return await discover.read(token, workspace_id)


@router.delete(prefix)
async def stop(workspace_id: UUID, request: Request, token: Token):
    discover = discover_for(request.app)
    await discover.cancel(token, workspace_id)
    return await discover.read(token, workspace_id)


@router.put(prefix + "/guidance")
async def guide(workspace_id: UUID, body: Guidance, request: Request, token: Token):
    """Save what the owner asks Discover for; answers like GET."""
    return await discover_for(request.app).guide(token, workspace_id, body.guidance)


@router.delete(prefix + "/up-next/{album_id}")
async def leave_up_next(
    workspace_id: UUID, album_id: UUID, request: Request, token: Token
):
    """Take an album off Up next; answers with the desk."""
    return await discover_for(request.app).leave_up_next(token, workspace_id, album_id)


@router.post(prefix + "/{discovery_id}")
async def decide(
    workspace_id: UUID,
    discovery_id: UUID,
    body: Decision,
    request: Request,
    token: Token,
):
    """Interested answers with the new desk; Passed with the card."""
    return await discover_for(request.app).decide(
        token, workspace_id, discovery_id, body.decision
    )


@router.post(prefix + "/{discovery_id}/undo")
async def undo(workspace_id: UUID, discovery_id: UUID, request: Request, token: Token):
    """Back in the queue; answers with the desk."""
    return await discover_for(request.app).undo(token, workspace_id, discovery_id)
