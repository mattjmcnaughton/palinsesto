"""Music sources: start and stop the MusicBrainz genre-tagging job.

The desk's `tagging` reports its progress, like `sync` for the library sync.
"""

from uuid import UUID

from fastapi import APIRouter, Request

from palinsesto.db import async_session
from palinsesto.routers.authentication import Session, Token
from palinsesto.services import desk
from palinsesto.services.sources import Sources

router = APIRouter(tags=["sources"])
prefix = "/api/workspaces/{workspace_id}/sources"


def sources_for(app) -> Sources:
    """One Sources per app; tests set `sources_transport` and `sources_interval`."""
    state = app.state
    if getattr(state, "sources", None) is None:
        state.sources = Sources(
            getattr(state, "sessions", async_session),
            state.auth_settings,
            getattr(state, "sources_transport", None),
            interval=getattr(state, "sources_interval", 1.0),
            busy_pause=getattr(state, "sources_busy_pause", 20.0),
        )
    return state.sources


@router.post(prefix + "/tags", status_code=202)
async def tag(workspace_id: UUID, request: Request, session: Session, token: Token):
    """Queue genre tagging for Unsorted albums, or return the run in progress."""
    run, created = await sources_for(request.app).start_tagging(token, workspace_id)
    wake = getattr(request.app.state, "wake_jobs", None)
    if wake:
        wake()
    return {
        "job": {"id": str(run), "created": created},
        "desk": await desk.read(session, token, workspace_id),
    }


@router.delete(prefix + "/tags")
async def cancel_tag(
    workspace_id: UUID, request: Request, session: Session, token: Token
):
    """Stop tagging. Albums already sorted keep their genre."""
    await sources_for(request.app).cancel_tagging(token, workspace_id)
    return await desk.read(session, token, workspace_id)
