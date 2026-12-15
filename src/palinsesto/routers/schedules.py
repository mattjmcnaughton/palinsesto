"""Schedules: read and save when automatic sessions, syncs and tagging run."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request

from palinsesto.db import async_session
from palinsesto.dtos.desk import ScheduleInput
from palinsesto.routers.authentication import Session, Token
from palinsesto.routers.desk import guided_for
from palinsesto.routers.producer import prep_for
from palinsesto.routers.spotify import connection_for
from palinsesto.services.schedules import Schedules

router = APIRouter(tags=["schedules"])
prefix = "/api/workspaces/{workspace_id}/schedules"


def schedules_for(app) -> Schedules:
    state = app.state
    if getattr(state, "schedules", None) is None:
        state.schedules = Schedules(
            getattr(state, "sessions", async_session),
            state.auth_settings,
            lambda: connection_for(app),
            lambda: prep_for(app),
            # Tests put a pydantic-ai FunctionModel here, as for Sequence.
            lambda: getattr(state, "sequence_model", None),
            lambda: guided_for(app),
        )
    return state.schedules


@router.get(prefix)
async def read(workspace_id: UUID, request: Request, session: Session, token: Token):
    return await schedules_for(request.app).read(session, token, workspace_id)


@router.put(prefix + "/{kind}")
async def save(
    workspace_id: UUID,
    kind: Literal["daily_mix", "discover", "library_sync", "genre_tagging"],
    body: ScheduleInput,
    request: Request,
    session: Session,
    token: Token,
):
    return await schedules_for(request.app).save(
        session, token, workspace_id, kind, body
    )
