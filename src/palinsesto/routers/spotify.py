"""The Workspace's Spotify connection: setup, Connect, sync, search, import, send.

No response here ever contains the client secret or a token.
"""

import asyncio
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import RedirectResponse

from palinsesto.db import async_session
from palinsesto.domains.playlist_names import playlist_name
from palinsesto.domains.show_sheet import Slot, week_cover, week_story
from palinsesto.dtos.desk import CredentialsInput, ImportInput, SearchInput
from palinsesto.routers.authentication import Session, Token
from palinsesto.routers.browser_auth import no_store, set_cookie
from palinsesto.services import desk
from palinsesto.services.spotify import Endpoints, SpotifyConnection

router = APIRouter(tags=["spotify"])
prefix = "/api/workspaces/{workspace_id}/spotify"
CONNECT_COOKIE = "palinsesto_spotify"


def connection_for(app) -> SpotifyConnection:
    config = app.state.auth_settings
    return SpotifyConnection(
        getattr(app.state, "sessions", async_session),
        config,
        Endpoints(
            config.spotify_accounts_url,
            config.spotify_api_url,
            getattr(app.state, "spotify_transport", None),
        ),
    )


def connection(request: Request) -> SpotifyConnection:
    return connection_for(request.app)


@router.get(prefix + "/setup")
async def setup(workspace_id: UUID, request: Request, session: Session, token: Token):
    """The redirect URI to paste into the Spotify app, and whether Spotify takes it."""
    async with session.begin():
        await desk.owned_workspace(session, token, workspace_id)
    return connection(request).setup()


@router.put(prefix + "/credentials")
async def credentials(
    workspace_id: UUID,
    body: CredentialsInput,
    request: Request,
    session: Session,
    token: Token,
):
    await connection(request).save_credentials(
        token, workspace_id, body.client_id, body.client_secret
    )
    return await desk.read(session, token, workspace_id)


@router.delete(prefix)
async def disconnect(
    workspace_id: UUID, request: Request, session: Session, token: Token
):
    await connection(request).disconnect(token, workspace_id)
    return await desk.read(session, token, workspace_id)


@router.get(prefix + "/connect")
async def connect(workspace_id: UUID, request: Request, token: Token):
    url, binding = await connection(request).begin(token, workspace_id)
    response = no_store(RedirectResponse(url, status_code=302))
    set_cookie(response, CONNECT_COOKIE, binding, 600)
    return response


@router.get("/api/spotify/callback")
async def callback(request: Request, token: Token):
    # Keep the authorization code out of access logs.
    query = request.query_params
    request.scope["query_string"] = b""
    await connection(request).complete(
        token,
        query.get("state"),
        request.cookies.get(CONNECT_COOKIE),
        query.get("code"),
        query.get("error"),
    )
    response = no_store(RedirectResponse("/#/settings", status_code=303))
    response.delete_cookie(
        CONNECT_COOKIE, secure=True, httponly=True, samesite="lax", path="/"
    )
    return response


@router.post(prefix + "/sync", status_code=202)
async def sync(workspace_id: UUID, request: Request, session: Session, token: Token):
    """Queue a library sync; the desk's `sync` reports its progress."""
    run, created = await connection(request).start_sync(token, workspace_id)
    wake = getattr(request.app.state, "wake_jobs", None)
    if wake:
        wake()
    return {
        "job": {"id": str(run), "created": created},
        "desk": await desk.read(session, token, workspace_id),
    }


@router.get(prefix + "/sync/imports")
async def sync_imports(
    workspace_id: UUID,
    request: Request,
    token: Token,
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=30, ge=1, le=100),
):
    """Albums the latest sync imported, newest first. Pass the last item's
    `cursor` as `before` for the next page; an empty list means the end."""
    return await connection(request).sync_imports(token, workspace_id, before, limit)


@router.delete(prefix + "/sync")
async def cancel_sync(
    workspace_id: UUID, request: Request, session: Session, token: Token
):
    """Stop the running sync. Albums it already imported stay."""
    await connection(request).cancel_sync(token, workspace_id)
    return await desk.read(session, token, workspace_id)


@router.post(prefix + "/search")
async def search(workspace_id: UUID, body: SearchInput, request: Request, token: Token):
    return await connection(request).search(token, workspace_id, body.q)


@router.post(prefix + "/import")
async def import_album(
    workspace_id: UUID,
    body: ImportInput,
    request: Request,
    session: Session,
    token: Token,
):
    album = await connection(request).import_album(token, workspace_id, body.ref)
    if body.add:
        return await desk.write(session, token, workspace_id, desk.add_entry(album))
    return await desk.read(session, token, workspace_id)


@router.post(prefix + "/daily/{day}")
async def send_day(
    workspace_id: UUID, day: date, request: Request, session: Session, token: Token
):
    await desk.send_daily(session, token, workspace_id, day, connection(request))
    return await desk.read(session, token, workspace_id)


@router.post(prefix + "/send")
async def send(workspace_id: UUID, request: Request, session: Session, token: Token):
    """Send the open week to a private playlist; album order is the log order."""
    current = await desk.read(session, token, workspace_id)
    week = next(w for w in current["weeks"] if w["id"] == current["current_week_id"])
    ids, refs, slots = [], [], []
    for entry in week["entries"]:
        album = current["albums"][entry["album_id"]]
        link = next((x for x in album["links"] if x["service"] == "spotify"), None)
        if link:
            ids.append(entry["album_id"])
            refs.append(link["ref"])
            names = [current["artists"][a]["name"] for a in album["artist_ids"]]
            slots.append(
                Slot(
                    album["title"],
                    ", ".join(names),
                    album["genre"],
                    album["seconds"],
                    entry["lane"],
                )
            )
    starts = datetime.fromisoformat(week["starts_on"]).date()
    name = playlist_name(current["playlist_names"]["weekly"], starts)
    story = week_story(starts, slots, week.get("brief") or "")
    policy = current["policy"]
    cover = await asyncio.to_thread(
        week_cover, starts, slots, policy["min_hours"], policy["max_hours"]
    )
    previous = (week["sent"] or {}).get("playlist_ref")
    playlist, tracks = await connection(request).send(
        token, workspace_id, name, story, cover, refs, previous
    )
    sent = {
        "at": datetime.now(UTC).isoformat(),
        "service": "spotify",
        "playlist_ref": playlist,
        "album_ids": ids,
        "tracks": tracks,
        "left_out": len(week["entries"]) - len(ids),
    }
    return await desk.write(session, token, workspace_id, desk.record_sent(sent))
