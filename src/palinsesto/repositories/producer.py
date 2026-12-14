"""Reads for the Producer: Picks, proposals, memories and conversations."""

from datetime import datetime

from sqlalchemy import delete, func, insert, select, update

from palinsesto.models.catalog import albums
from palinsesto.models.producer import (
    conversations,
    memories,
    messages,
    picks,
    proposals,
)


async def rows(session, query):
    return (await session.execute(query)).mappings().all()


async def picks_of(session, workspace_id: int) -> list[dict]:
    """The Workspace's Picks, newest first, keyed by album UUID strings."""
    found = await rows(
        session,
        select(albums.c.uuid, picks.c.reason, picks.c.up_next, picks.c.created_at)
        .join(albums, albums.c.id == picks.c.album_id)
        .where(picks.c.workspace_id == workspace_id)
        .order_by(picks.c.created_at.desc(), picks.c.id.desc()),
    )
    return [
        {
            "album_id": str(r["uuid"]),
            "reason": r["reason"],
            "up_next": r["up_next"],
            # The UTC day; a Pick made late on a Sunday evening in New York
            # counts from Monday, which only matters for the week it closes.
            "picked_on": r["created_at"].date().isoformat(),
        }
        for r in found
    ]


async def proposals_of(
    session,
    workspace_id: int,
    state: str | None = "pending",
    tools: tuple[str, ...] | None = None,
):
    query = select(proposals).where(proposals.c.workspace_id == workspace_id)
    if state:
        query = query.where(proposals.c.state == state)
    if tools:
        query = query.where(proposals.c.tool.in_(tools))
    return await rows(session, query.order_by(proposals.c.id.desc()).limit(50))


async def proposal(session, workspace_id: int, proposal_uuid, *, lock=False):
    query = select(proposals).where(
        proposals.c.workspace_id == workspace_id, proposals.c.uuid == proposal_uuid
    )
    if lock:
        query = query.with_for_update()
    return (await session.execute(query)).mappings().first()


async def memories_of(session, user_id: int, states=("proposed", "kept")):
    return await rows(
        session,
        select(memories)
        .where(memories.c.user_id == user_id, memories.c.state.in_(states))
        .order_by(memories.c.id),
    )


async def memory(session, user_id: int, memory_uuid, *, lock=False):
    query = select(memories).where(
        memories.c.user_id == user_id, memories.c.uuid == memory_uuid
    )
    if lock:
        query = query.with_for_update()
    return (await session.execute(query)).mappings().first()


async def purge_conversations(session, user_id: int, before: datetime) -> None:
    """Conversations are kept 30 days after their last turn."""
    await session.execute(
        delete(conversations).where(
            conversations.c.user_id == user_id, conversations.c.last_turn_at < before
        )
    )


async def latest_conversation(session, user_id: int, workspace_id: int):
    return (
        (
            await session.execute(
                select(conversations)
                .where(
                    conversations.c.user_id == user_id,
                    conversations.c.workspace_id == workspace_id,
                )
                .order_by(conversations.c.last_turn_at.desc())
                .limit(1)
            )
        )
        .mappings()
        .first()
    )


async def messages_of(session, conversation_id: int, limit: int | None = None):
    query = (
        select(messages)
        .where(messages.c.conversation_id == conversation_id)
        .order_by(messages.c.position.desc())
    )
    if limit:
        query = query.limit(limit)
    return list(reversed(await rows(session, query)))


async def owner_messages_since(session, user_id: int, since: datetime) -> int:
    return await session.scalar(
        select(func.count())
        .select_from(messages)
        .join(conversations, conversations.c.id == messages.c.conversation_id)
        .where(
            conversations.c.user_id == user_id,
            messages.c.role == "owner",
            messages.c.created_at >= since,
        )
    )


async def append_turn(
    session,
    user_id: int,
    workspace_id: int,
    now: datetime,
    owner: str,
    reply: str,
    drafted,
) -> str:
    """Store one turn in the latest conversation, starting one if needed."""
    row = await latest_conversation(session, user_id, workspace_id)
    if row is None:
        row = (
            (
                await session.execute(
                    insert(conversations)
                    .values(
                        user_id=user_id, workspace_id=workspace_id, last_turn_at=now
                    )
                    .returning(conversations)
                )
            )
            .mappings()
            .one()
        )
    position = await session.scalar(
        select(func.coalesce(func.max(messages.c.position), -1)).where(
            messages.c.conversation_id == row["id"]
        )
    )
    await session.execute(
        insert(messages).values(
            [
                {
                    "conversation_id": row["id"],
                    "position": position + 1,
                    "role": "owner",
                    "content": owner,
                    # Every row names every column: a multi-row insert takes
                    # its columns from the first row.
                    "drafted": [],
                },
                {
                    "conversation_id": row["id"],
                    "position": position + 2,
                    "role": "producer",
                    "content": reply,
                    "drafted": drafted,
                },
            ]
        )
    )
    await session.execute(
        update(conversations)
        .where(conversations.c.id == row["id"])
        .values(last_turn_at=now)
    )
    return str(row["uuid"])
