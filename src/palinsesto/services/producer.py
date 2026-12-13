"""What only the owner does with the Producer's work, in the browser.

Apply or dismiss a proposal, keep or dismiss a proposed memory, and forget a
kept one. None of these is in the tool catalog, and
each refuses an API key: an agent can draft, never approve. Applying validates
the stored tool input again with the tool's own model, and runs the same desk
change as the app, under the Workspace lock.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import update

from palinsesto.models.producer import memories, proposals
from palinsesto.repositories import producer as repo
from palinsesto.services import desk, model_keys
from palinsesto.services.access import (
    AuthenticatedActor,
    RejectionError,
    owned_workspace,
    revalidate_actor,
)
from palinsesto.services.openrouter import provider_label
from palinsesto.services.tools import GenreInput, PickInput

# Conversations are kept this long after their last turn.
RETENTION_DAYS = 30


def browser_only(actor: AuthenticatedActor) -> AuthenticatedActor:
    if actor.credential_kind != "session":
        raise RejectionError(
            "browser_only", "Only the owner can do this, in Palinsesto.", 403
        )
    return actor


def proposal_view(row) -> dict:
    shown = row["display"]
    return {
        "id": str(row["uuid"]),
        "tool": row["tool"],
        "state": row["state"],
        "interface": row["interface"],
        "error": row["error"],
        "created_at": row["created_at"].isoformat(),
        **{
            k: shown.get(k)
            for k in (
                "album_id",
                "spotify_ref",
                "title",
                "artists",
                "year",
                "genre",
                "image_url",
                "reason",
            )
        },
    }


def memory_view(row) -> dict:
    return {
        "id": str(row["uuid"]),
        "text": row["text"],
        "state": row["state"],
        "interface": row["interface"],
        "created_at": row["created_at"].isoformat(),
    }


async def overview(session, actor, workspace_uuid: UUID, config) -> dict:
    """The Producer pane and its settings: proposals, memories and the key."""
    browser_only(actor)
    async with session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid)
        pending = await repo.proposals_of(session, workspace["id"])
        found = await repo.memories_of(session, actor.user_id)
        key = await model_keys.row_of(session, actor.user_id)
    return {
        "proposals": [proposal_view(p) for p in pending],
        "memories": [memory_view(m) for m in found],
        "model_key": model_keys.view(key),
        "provider": provider_label(config),
        "web_tools": bool(config.producer_web_tools),
    }


async def usage(session, actor, config, transport=None) -> dict:
    browser_only(actor)
    async with session.begin():
        await revalidate_actor(session, actor)
        key = await model_keys.key_for(session, actor.user_id, config)
    if key is None:
        return {"state": "missing"}
    return {"state": "provisioned", **await model_keys.usage(key, config, transport)}


async def resolve_memory(session, actor, memory_uuid: UUID, state: str) -> dict:
    """Keep or dismiss a proposed memory, or dismiss (forget) a kept one."""
    browser_only(actor)
    async with session.begin():
        await revalidate_actor(session, actor, lock=True)
        row = await repo.memory(session, actor.user_id, memory_uuid, lock=True)
        if row is None:
            raise RejectionError("memory_not_found", "No such memory.", 404)
        if row["state"] == "dismissed" or (row["state"] == "kept" and state == "kept"):
            raise RejectionError(
                "memory_closed", "That memory is already settled.", 409
            )
        result = (
            (
                await session.execute(
                    update(memories)
                    .where(memories.c.id == row["id"])
                    .values(state=state, resolved_at=datetime.now(UTC))
                    .returning(memories)
                )
            )
            .mappings()
            .one()
        )
    return memory_view(result)


async def _pending(session, workspace_id: int, proposal_uuid: UUID):
    row = await repo.proposal(session, workspace_id, proposal_uuid, lock=True)
    if row is None:
        raise RejectionError("proposal_not_found", "No such proposal.", 404)
    if row["state"] != "pending":
        raise RejectionError(
            "proposal_closed", "That proposal is already settled.", 409
        )
    return row


async def _settle(session, row, state: str, error: str | None = None) -> None:
    await session.execute(
        update(proposals)
        .where(proposals.c.id == row["id"])
        .values(state=state, error=error, resolved_at=datetime.now(UTC))
    )


async def dismiss(session, actor, workspace_uuid: UUID, proposal_uuid: UUID) -> dict:
    browser_only(actor)
    async with session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid, lock=True)
        row = await _pending(session, workspace["id"], proposal_uuid)
        await _settle(session, row, "dismissed")
    return {"id": str(proposal_uuid), "state": "dismissed"}


async def apply(
    sessions, actor, workspace_uuid: UUID, proposal_uuid: UUID, spotify
) -> dict:
    """Apply a pending proposal and return the new desk."""
    browser_only(actor)
    async with sessions() as session, session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid)
        row = await repo.proposal(session, workspace["id"], proposal_uuid)
        if row is None:
            raise RejectionError("proposal_not_found", "No such proposal.", 404)
        if row["state"] != "pending":
            raise RejectionError(
                "proposal_closed", "That proposal is already settled.", 409
            )
    if row["tool"] == "propose_pick":
        args = PickInput.model_validate(row["input"])
        album_uuid = args.album_id
        if album_uuid is None:
            # Imported outside the lock: a Spotify call never holds the Workspace.
            album_uuid = await spotify.import_album(
                actor, workspace_uuid, args.spotify_ref
            )
        apply_change = desk.add_pick(album_uuid, args.reason)
    elif row["tool"] == "propose_genre":
        genre = GenreInput.model_validate(row["input"])
        apply_change = desk.album_genre(genre.album_id, genre.genre)
    else:
        raise RejectionError("unknown_tool", "This proposal can't be applied.", 422)

    async def change(session, workspace):
        pending = await _pending(session, workspace["id"], proposal_uuid)
        await apply_change(session, workspace)
        await _settle(session, pending, "applied")

    async with sessions() as session:
        return await desk.write(session, actor, workspace_uuid, change)


async def conversation(sessions, actor, workspace_uuid: UUID) -> dict:
    """The latest conversation, with each drafted card's current state."""
    browser_only(actor)
    async with sessions() as session, session.begin():
        workspace = await owned_workspace(session, actor, workspace_uuid)
        await repo.purge_conversations(
            session, actor.user_id, datetime.now(UTC) - timedelta(days=RETENTION_DAYS)
        )
        row = await repo.latest_conversation(session, actor.user_id, workspace["id"])
        if row is None:
            return {"id": None, "messages": []}
        found = await repo.messages_of(session, row["id"])
        result = []
        for m in found:
            cards = []
            for d in m["drafted"] or []:
                if d["kind"] == "proposal":
                    p = await repo.proposal(session, workspace["id"], UUID(d["id"]))
                    if p:
                        cards.append({"kind": "proposal", **proposal_view(p)})
                else:
                    x = await repo.memory(session, actor.user_id, UUID(d["id"]))
                    if x:
                        cards.append({"kind": "memory", **memory_view(x)})
            result.append({"role": m["role"], "content": m["content"], "cards": cards})
    return {"id": str(row["uuid"]), "messages": result}


async def clear(sessions, actor, workspace_uuid: UUID) -> None:
    browser_only(actor)
    async with sessions() as session, session.begin():
        await owned_workspace(session, actor, workspace_uuid)
        await repo.purge_conversations(
            session, actor.user_id, datetime.now(UTC) + timedelta(days=1)
        )
