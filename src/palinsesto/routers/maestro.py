"""The Maestro: its pane, turns over SSE, proposals and memories, API keys,
and the tool catalog over REST for outside agents.

Pane routes take a browser session (cookie and CSRF). The tool routes take a
Bearer API key only, so an agent with a key reaches the catalog and nothing
else: it can draft, never apply.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from sqlalchemy import select

from palinsesto.db import async_session
from palinsesto.models.accounts import workspaces
from palinsesto.routers.authentication import Session, Token
from palinsesto.routers.sources import sources_for
from palinsesto.routers.spotify import connection, connection_for
from palinsesto.services import api_keys, maestro
from palinsesto.services.access import AuthenticatedActor, RejectionError
from palinsesto.services.tools import CATALOG, ToolContext, call

router = APIRouter(tags=["maestro"])
prefix = "/api/workspaces/{workspace_id}/maestro"
SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


def sessions_of(request: Request):
    return getattr(request.app.state, "sessions", async_session)


def turns(request: Request):
    state = request.app.state
    if getattr(state, "maestro_turns", None) is None:
        # Imported on the first turn: pydantic-ai costs startup time on the Box.
        from palinsesto.services.maestro_turns import MaestroTurns

        state.maestro_turns = MaestroTurns(
            state.auth_settings,
            sessions_of(request),
            # Only app state, never this request, outlives the request.
            lambda: connection_for(request.app),
            lambda: sources_for(request.app),
        )
    return state.maestro_turns


def prep_for(app):
    """Monday's Prep: its job, scheduler and reads, one per app."""
    from palinsesto.services.prep import Prep

    state = app.state
    if getattr(state, "prep", None) is None:
        state.prep = Prep(
            getattr(state, "sessions", async_session),
            state.auth_settings,
            lambda: sources_for(app),
            lambda: connection_for(app),
        )
    return state.prep


@router.get(prefix + "/prep")
async def prep_sheet(
    workspace_id: UUID, request: Request, session: Session, token: Token
):
    """The latest Monday Prep and its run."""
    return await prep_for(request.app).read(session, token, workspace_id)


@router.post(prefix + "/prep", status_code=202)
async def prepare(workspace_id: UUID, request: Request, session: Session, token: Token):
    """Prepare this week now; replaces this week's Prep. Costs one model call."""
    prep = prep_for(request.app)
    await prep.start(token, workspace_id)
    wake = getattr(request.app.state, "wake_jobs", None)
    if wake:
        wake()
    return await prep.read(session, token, workspace_id)


class MessageInput(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class KeyInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)


@router.get(prefix)
async def overview(
    workspace_id: UUID, request: Request, session: Session, token: Token
):
    config = request.app.state.auth_settings
    return await maestro.overview(session, token, workspace_id, config)


@router.get(prefix + "/usage")
async def usage(workspace_id: UUID, request: Request, session: Session, token: Token):
    config = request.app.state.auth_settings
    transport = getattr(request.app.state, "openrouter_transport", None)
    return await maestro.usage(session, token, config, transport)


@router.get(prefix + "/conversation")
async def read_conversation(workspace_id: UUID, request: Request, token: Token):
    """The latest conversation, and `pending`: the owner's message of a turn
    still running, which isn't stored until it settles."""
    found = await maestro.conversation(sessions_of(request), token, workspace_id)
    return {**found, "pending": turns(request).pending(token, workspace_id)}


@router.delete(prefix + "/conversation", status_code=204)
async def clear_conversation(workspace_id: UUID, request: Request, token: Token):
    await maestro.clear(sessions_of(request), token, workspace_id)


@router.post(prefix + "/messages")
async def send(workspace_id: UUID, body: MessageInput, request: Request, token: Token):
    """One turn, streamed as server-sent events: delta, tool, proposal, memory,
    then done or error. The turn finishes even if the connection drops."""
    service = turns(request)
    turn = await service.admit(token, workspace_id, body.content)
    run = service.start(turn)
    return StreamingResponse(
        service.follow(run), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.post(prefix + "/proposals/{proposal_id}/apply")
async def apply(workspace_id: UUID, proposal_id: UUID, request: Request, token: Token):
    """Apply a proposal; returns the new desk."""
    return await maestro.apply(
        sessions_of(request),
        token,
        workspace_id,
        proposal_id,
        connection(request),
        sources_for(request.app),
    )


@router.post(prefix + "/proposals/{proposal_id}/undo")
async def undo(workspace_id: UUID, proposal_id: UUID, request: Request, token: Token):
    """Undo an applied Tune proposal; returns the new desk."""
    return await maestro.undo(sessions_of(request), token, workspace_id, proposal_id)


@router.post(prefix + "/proposals/{proposal_id}/dismiss")
async def dismiss(
    workspace_id: UUID, proposal_id: UUID, session: Session, token: Token
):
    return await maestro.dismiss(session, token, workspace_id, proposal_id)


@router.post(prefix + "/memories/{memory_id}/keep")
async def keep(workspace_id: UUID, memory_id: UUID, session: Session, token: Token):
    return await maestro.resolve_memory(session, token, memory_id, "kept")


@router.post(prefix + "/memories/{memory_id}/dismiss")
async def forget(workspace_id: UUID, memory_id: UUID, session: Session, token: Token):
    return await maestro.resolve_memory(session, token, memory_id, "dismissed")


# API keys: browser only, never in the catalog.


@router.get("/api/api-keys")
async def list_keys(session: Session, token: Token):
    return await api_keys.list_keys(session, maestro.browser_only(token))


@router.post("/api/api-keys", status_code=201)
async def create_key(body: KeyInput, session: Session, token: Token):
    return await api_keys.create(session, maestro.browser_only(token), body.name)


@router.delete("/api/api-keys/{key_id}", status_code=204)
async def revoke_key(key_id: UUID, session: Session, token: Token):
    await api_keys.revoke(session, maestro.browser_only(token), key_id)


# The tool catalog over REST, for agents with a key.


async def key_actor(request: Request) -> AuthenticatedActor:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise RejectionError("invalid_credential", "Send an API key as Bearer.", 401)
    return await api_keys.resolve(sessions_of(request), header[7:].strip(), "api")


KeyActor = Annotated[AuthenticatedActor, Depends(key_actor)]


async def own_workspace(sessions, actor: AuthenticatedActor) -> UUID:
    """A User owns exactly one Workspace; key callers never name it."""
    async with sessions() as session:
        found = await session.scalar(
            select(workspaces.c.uuid).where(workspaces.c.owner_id == actor.user_id)
        )
    if found is None:
        raise RejectionError("workspace_not_found", "No such workspace.", 404)
    return found


def tool_context(request: Request, actor: AuthenticatedActor, workspace: UUID):
    return ToolContext(
        sessions_of(request),
        actor,
        workspace,
        connection(request),
        sources_for(request.app),
    )


@router.get("/api/tools")
async def list_tools(actor: KeyActor):
    return {
        "tools": [
            {
                "name": t.name,
                "description": t.description,
                "writes": t.writes,
                "input_schema": t.input.model_json_schema(),
            }
            for t in CATALOG.values()
        ]
    }


@router.post("/api/tools/{name}")
async def run_tool(name: str, request: Request, actor: KeyActor):
    try:
        arguments = await request.json()
    except ValueError:
        raise RejectionError("invalid_arguments", "Send a JSON object.", 422) from None
    if not isinstance(arguments, dict):
        raise RejectionError("invalid_arguments", "Send a JSON object.", 422)
    workspace = await own_workspace(sessions_of(request), actor)
    return await call(tool_context(request, actor, workspace), name, arguments)


# The same routes under /producer, Maestro's name until 15 December 2026, so a
# browser tab opened before the rename keeps working. Remove after 15 January
# 2027, with the old tool names (services/tools.RENAMED).
for _route in [
    r for r in router.routes if isinstance(r, APIRoute) and r.path.startswith(prefix)
]:
    router.add_api_route(
        _route.path.replace(prefix, "/api/workspaces/{workspace_id}/producer"),
        _route.endpoint,
        methods=sorted(_route.methods or ()),
        status_code=_route.status_code,
        include_in_schema=False,
    )
