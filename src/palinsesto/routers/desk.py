"""The desk API: one Workspace's Library, spin sessions, entries, stars and rules.

Every write returns the whole desk, the same shape GET returns.
"""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Request

from palinsesto.db import async_session
from palinsesto.domains.candidates import Rules
from palinsesto.dtos.desk import (
    AddAlbumInput,
    AgainInput,
    AlbumInput,
    AlbumRef,
    BriefInput,
    DayTuneInput,
    EntryInput,
    FeatureRef,
    FinalInput,
    FindAlbumInput,
    KickInput,
    LineupInput,
    MarkInput,
    MoveInput,
    OrderInput,
    PlaylistNamesInput,
    PublicProfileInput,
    RefineInput,
    RulesInput,
    SequenceInput,
    SkipInput,
    TuneInput,
    UpcomingInput,
)
from palinsesto.routers.authentication import Session, Token
from palinsesto.routers.sources import sources_for
from palinsesto.routers.spotify import connection_for
from palinsesto.services import desk, finder, refine, sequence
from palinsesto.services.access import owned_workspace
from palinsesto.services.guided import Guided

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["desk"])


@router.get("/desk")
async def read_desk(workspace_id: UUID, session: Session, token: Token):
    return await desk.read(session, token, workspace_id)


@router.get("/jobs")
async def read_jobs(workspace_id: UUID, session: Session, token: Token):
    """The desk's `sync`, `tagging` and `trails`, for following a run until it ends."""
    return await desk.job_runs(session, token, workspace_id)


@router.put("/tune")
async def tune(workspace_id: UUID, body: TuneInput, session: Session, token: Token):
    settings = body.model_dump(exclude={"rules"})
    rules = None if body.rules is None else Rules(**body.rules.model_dump())
    return await desk.write(
        session, token, workspace_id, desk.save_tune(settings, rules)
    )


@router.put("/playlist-names")
async def playlist_names(
    workspace_id: UUID, body: PlaylistNamesInput, session: Session, token: Token
):
    return await desk.write(
        session, token, workspace_id, desk.save_playlist_names(body.model_dump())
    )


@router.put("/public-profile")
async def public_profile(
    workspace_id: UUID, body: PublicProfileInput, session: Session, token: Token
):
    """Turn the public page on or off and choose what it shows. It is rewritten
    with every desk read and write while it is on."""
    return await desk.write(
        session, token, workspace_id, desk.save_public_profile(body.model_dump())
    )


@router.put("/spin-session/lineup")
async def lineup(workspace_id: UUID, body: LineupInput, session: Session, token: Token):
    change = desk.set_lineup(body.album_ids, body.slots())
    return await desk.write(session, token, workspace_id, change)


def guided_for(app) -> Guided:
    state = app.state
    if getattr(state, "guided", None) is None:
        state.guided = Guided(
            getattr(state, "sessions", async_session),
            state.auth_settings,
            lambda: sources_for(app),
            lambda: connection_for(app),
            # Tests put a pydantic-ai FunctionModel here, as for Sequence.
            lambda: getattr(state, "generate_model", None),
        )
    return state.guided


@router.post("/spin-session/generate")
async def generate(workspace_id: UUID, request: Request, token: Token):
    """Fill the lineup from Tune and the guidance and brief, keeping albums
    already on it."""
    return await guided_for(request.app).generate(token, workspace_id)


@router.put("/spin-session/finalize")
async def finalize(
    workspace_id: UUID, body: FinalInput, session: Session, token: Token
):
    """Lock the lineup for sending, or reopen it to refine."""
    return await desk.write(session, token, workspace_id, desk.finalize(body.final))


@router.put("/spin-session/brief")
async def brief(workspace_id: UUID, body: BriefInput, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.set_brief(body.brief))


@router.put("/spin-session/tune")
async def day_tune(
    workspace_id: UUID, body: DayTuneInput, session: Session, token: Token
):
    """Give the open session its own Tune sliders, or go back to the Workspace's."""
    change = desk.set_day_tune(body.model_dump()["tune"])
    return await desk.write(session, token, workspace_id, change)


@router.put("/upcoming-sessions/{day}")
async def upcoming(
    workspace_id: UUID, day: date, body: UpcomingInput, session: Session, token: Token
):
    """Write the brief or Tune of a day after the open session's, ahead of it."""
    change = desk.plan_upcoming(day, body.plan())
    return await desk.write(session, token, workspace_id, change)


@router.post("/spin-session/entries")
async def add(workspace_id: UUID, body: AlbumRef, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.add_entry(body.album_id))


@router.delete("/spin-session/entries/{album_id}")
async def remove(workspace_id: UUID, album_id: UUID, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.remove_entry(album_id))


@router.post("/spin-session/move")
async def move(workspace_id: UUID, body: MoveInput, session: Session, token: Token):
    change = desk.move_entry(body.album_id, body.to)
    return await desk.write(session, token, workspace_id, change)


@router.post("/spin-session/features/clear")
async def clear_feature(
    workspace_id: UUID, body: FeatureRef, session: Session, token: Token
):
    """Break a Feature up; its albums stay on the lineup."""
    change = desk.clear_feature(body.title)
    return await desk.write(session, token, workspace_id, change)


@router.put("/spin-session/order")
async def order(workspace_id: UUID, body: OrderInput, session: Session, token: Token):
    slots = {"opener": body.opener, "closer": body.closer}
    change = desk.set_order(body.album_ids, slots)
    return await desk.write(session, token, workspace_id, change)


@router.post("/sequence")
async def draft_sequence(
    workspace_id: UUID, body: SequenceInput, request: Request, token: Token
):
    """Draft an order for these albums. Writes nothing; PUT the order to apply."""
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


def wake_jobs(request: Request) -> None:
    wake = getattr(request.app.state, "wake_jobs", None)
    if wake:
        wake()


@router.get("/spin-session/refine")
async def refine_conversation(workspace_id: UUID, request: Request, token: Token):
    """The open session's Refine conversation, oldest turn first."""
    found, wake = await refine.refine_for(request.app).read(token, workspace_id)
    if wake:
        wake_jobs(request)
    return found


@router.post("/spin-session/refine", status_code=202)
async def refine_ask(
    workspace_id: UUID, body: RefineInput, request: Request, token: Token
):
    """Send the owner's message; the Maestro's reply is answered by a job run
    and read with GET. Writes nothing to the lineup; PUT it to apply."""
    found = await refine.refine_for(request.app).ask(token, workspace_id, body.message)
    wake_jobs(request)
    return found


@router.delete("/spin-session/refine")
async def refine_clear(workspace_id: UUID, request: Request, token: Token):
    return await refine.refine_for(request.app).clear(token, workspace_id)


@router.post("/spin-session/skip")
async def skip(workspace_id: UUID, body: SkipInput, session: Session, token: Token):
    return await desk.write(session, token, workspace_id, desk.skip(body.album_id))


@router.post("/spin-session/next")
async def start_next(workspace_id: UUID, session: Session, token: Token):
    """Close the open session and start the next one."""
    return await desk.write(session, token, workspace_id, desk.start_next())


@router.patch("/spin-sessions/{session_id}/entries/{album_id}")
async def mark(
    workspace_id: UUID,
    session_id: UUID,
    album_id: UUID,
    body: EntryInput,
    session: Session,
    token: Token,
):
    change = desk.mark_entry(session_id, album_id, entry_values(body))
    return await desk.write(session, token, workspace_id, change)


def entry_values(body: EntryInput) -> dict:
    values: dict = {}
    if body.clear_rating:
        values.update(stars=None, missed=False)
    elif body.missed:
        values.update(stars=None, missed=True)
    elif body.stars:
        values.update(stars=body.stars, missed=False)
    if body.note is not None:
        values["note"] = body.note
    return values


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


@router.put("/artists/{artist_id}/mark")
async def mark_artist(
    workspace_id: UUID, artist_id: UUID, body: MarkInput, session: Session, token: Token
):
    """Favourite or block an artist, or clear the mark with null."""
    change = desk.mark_artist(artist_id, body.mark)
    return await desk.write(session, token, workspace_id, change)


@router.post("/albums/find")
async def find_album(
    workspace_id: UUID,
    body: FindAlbumInput,
    request: Request,
    session: Session,
    token: Token,
):
    """An album by title and artist, from MusicBrainz first and from Spotify
    only when MusicBrainz lacks it, or null. Adds nothing."""
    async with session.begin():
        workspace = await owned_workspace(session, token, workspace_id)
    app = request.app
    found = await finder.look_up(
        getattr(app.state, "sessions", async_session),
        sources_for(app),
        connection_for(app),
        token,
        workspace,
        body.title,
        body.artist,
    )
    return {"album": found}


@router.post("/albums")
async def add_album(
    workspace_id: UUID,
    body: AddAlbumInput,
    request: Request,
    session: Session,
    token: Token,
):
    """Add an album from Find to the Library, marked as asked."""
    async with session.begin():
        workspace = await owned_workspace(session, token, workspace_id)
    app = request.app
    album = await finder.add(
        getattr(app.state, "sessions", async_session),
        sources_for(app),
        connection_for(app),
        token,
        workspace,
        str(body.musicbrainz_id) if body.musicbrainz_id else None,
        body.spotify_ref,
    )
    if body.again is None:
        return await desk.read(session, token, workspace_id)
    change = desk.album_again(album, body.again)
    return await desk.write(session, token, workspace_id, change)


@router.put("/albums/{album_id}/again")
async def play_again(
    workspace_id: UUID, album_id: UUID, body: AgainInput, session: Session, token: Token
):
    """Mark an album Play again soon, Must include or Keep all week, or clear
    it with null."""
    change = desk.album_again(album_id, body.again)
    return await desk.write(session, token, workspace_id, change)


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


@router.put("/rules")
async def rules(workspace_id: UUID, body: RulesInput, session: Session, token: Token):
    change = desk.set_rules(Rules(**body.model_dump()))
    return await desk.write(session, token, workspace_id, change)
