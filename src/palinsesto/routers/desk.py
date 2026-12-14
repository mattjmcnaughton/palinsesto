"""The desk API: one Workspace's catalog, weeks, log entries, verdicts and policy.

Every write returns the whole desk, the same shape GET returns.
"""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Request

from palinsesto.db import async_session
from palinsesto.domains.rotation import Policy
from palinsesto.dtos.desk import (
    AlbumInput,
    AlbumRef,
    BriefInput,
    DailyMixInput,
    EntryInput,
    FeatureRef,
    KickInput,
    MixSettingsInput,
    MoveInput,
    OrderInput,
    PlaylistNamesInput,
    PolicyInput,
    RefineInput,
    SequenceInput,
    SkipInput,
)
from palinsesto.routers.authentication import Session, Token
from palinsesto.services import desk, refine, sequence

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["desk"])


@router.get("/desk")
async def read_desk(workspace_id: UUID, session: Session, token: Token):
    return await desk.read(session, token, workspace_id)


@router.put("/mix-settings")
async def mix_settings(
    workspace_id: UUID, body: MixSettingsInput, session: Session, token: Token
):
    return await desk.write(
        session, token, workspace_id, desk.save_mix_settings(body.model_dump())
    )


@router.put("/playlist-names")
async def playlist_names(
    workspace_id: UUID, body: PlaylistNamesInput, session: Session, token: Token
):
    return await desk.write(
        session, token, workspace_id, desk.save_playlist_names(body.model_dump())
    )


@router.put("/daily/{day}")
async def daily(
    workspace_id: UUID, day: date, body: DailyMixInput, session: Session, token: Token
):
    return await desk.write(
        session, token, workspace_id, desk.save_daily(day, body.album_ids, body.slots())
    )


@router.put("/log/brief")
async def brief(workspace_id: UUID, body: BriefInput, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.set_brief(body.brief))


@router.post("/log/entries")
async def add(workspace_id: UUID, body: AlbumRef, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.add_entry(body.album_id))


@router.delete("/log/entries/{album_id}")
async def remove(workspace_id: UUID, album_id: UUID, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.remove_entry(album_id))


@router.post("/log/move")
async def move(workspace_id: UUID, body: MoveInput, session: Session, token: Token):
    change = desk.move_entry(body.album_id, body.to)
    return await desk.write(session, token, workspace_id, change)


@router.post("/log/features/clear")
async def clear_feature(
    workspace_id: UUID, body: FeatureRef, session: Session, token: Token
):
    """Break a Feature up; its albums stay on the log."""
    change = desk.clear_feature(body.title)
    return await desk.write(session, token, workspace_id, change)


@router.put("/log/order")
async def order(workspace_id: UUID, body: OrderInput, session: Session, token: Token):
    slots = {"opener": body.opener, "closer": body.closer}
    change = desk.set_order(body.album_ids, slots)
    return await desk.write(session, token, workspace_id, change)


@router.post("/sequence")
async def draft_sequence(
    workspace_id: UUID, body: SequenceInput, request: Request, token: Token
):
    """Draft an air order for these albums. Writes nothing; PUT the order to apply."""
    state = request.app.state
    return await sequence.draft(
        getattr(state, "sessions", async_session),
        token,
        workspace_id,
        body,
        state.auth_settings,
        # Tests put a pydantic-ai FunctionModel here.
        model_override=getattr(state, "sequence_model", None),
    )


@router.post("/refine")
async def draft_refine(
    workspace_id: UUID, body: RefineInput, request: Request, token: Token
):
    """Revise a daily mix's lineup to the owner's feedback. Writes nothing; PUT
    the daily mix to apply."""
    state = request.app.state
    return await refine.draft(
        getattr(state, "sessions", async_session),
        token,
        workspace_id,
        body,
        state.auth_settings,
        # Tests put a pydantic-ai FunctionModel here.
        model_override=getattr(state, "refine_model", None),
    )


@router.post("/log/skip")
async def skip(workspace_id: UUID, body: SkipInput, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.skip(body.album_id))


@router.post("/log/close")
async def close(workspace_id: UUID, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.close_week())


@router.patch("/weeks/{week_id}/entries/{album_id}")
async def mark(
    workspace_id: UUID,
    week_id: UUID,
    album_id: UUID,
    body: EntryInput,
    session: Session,
    token: Token,
):
    change = desk.mark_entry(week_id, album_id, entry_values(body))
    return await desk.write(session, token, workspace_id, change)


def entry_values(body: EntryInput) -> dict:
    values: dict = {}
    if body.clear_verdict:
        values["verdict"] = None
    elif body.verdict:
        values["verdict"] = body.verdict
    if body.note is not None:
        values["note"] = body.note
    return values


@router.patch("/daily/{day}/entries/{album_id}")
async def mark_daily(
    workspace_id: UUID,
    day: date,
    album_id: UUID,
    body: EntryInput,
    session: Session,
    token: Token,
):
    change = desk.mark_daily(day, album_id, entry_values(body))
    return await desk.write(session, token, workspace_id, change)


@router.patch("/albums/{album_id}")
async def edit_album(
    workspace_id: UUID, album_id: UUID, body: AlbumInput, session: Session, token: Token
):
    result = None
    if body.note is not None:
        result = await desk.write(
            session, token, workspace_id, desk.album_note(album_id, body.note)
        )
    if body.genre is not None:
        result = await desk.write(
            session, token, workspace_id, desk.album_genre(album_id, body.genre)
        )
    return result or await desk.read(session, token, workspace_id)


@router.put("/albums/{album_id}/kick")
async def kick(
    workspace_id: UUID, album_id: UUID, body: KickInput, session: Session, token: Token
):
    change = desk.kick(album_id, body.weeks)
    return await desk.write(session, token, workspace_id, change)


@router.delete("/albums/{album_id}/kick")
async def bring_back(
    workspace_id: UUID, album_id: UUID, session: Session, token: Token
):
    return await desk.write(session, token, workspace_id, desk.bring_back(album_id))


@router.delete("/albums/{album_id}/links/{service}")
async def unlink(
    workspace_id: UUID, album_id: UUID, service: str, session: Session, token: Token
):
    return await desk.write(
        session, token, workspace_id, desk.unlink(album_id, service)
    )


@router.delete("/picks/{album_id}")
async def remove_pick(
    workspace_id: UUID, album_id: UUID, session: Session, token: Token
):
    return await desk.write(session, token, workspace_id, desk.remove_pick(album_id))


@router.put("/policy")
async def policy(workspace_id: UUID, body: PolicyInput, session: Session, token: Token):
    change = desk.set_policy(Policy(**body.model_dump()))
    return await desk.write(session, token, workspace_id, change)
