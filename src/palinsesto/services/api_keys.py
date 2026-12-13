"""API keys: how outside agents reach the tool catalog, over MCP or REST.

A key acts for the User who made it, on their Workspace, through the tool
catalog only. It is not a browser credential: no other route accepts it, so
an agent holding a key can draft proposals and memories but never apply them.
Only the database keeps its SHA-256 digest; the secret is shown once.
"""

import secrets
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import insert, select, update

from palinsesto.models.producer import api_keys
from palinsesto.services.access import (
    AuthenticatedActor,
    RejectionError,
    digest,
    invalid_credential,
    revalidate_actor,
)

PREFIX = "pal_"
MAX_KEYS = 10


def _view(row) -> dict:
    return {
        "id": str(row["uuid"]),
        "name": row["name"],
        "hint": row["hint"],
        "created_at": row["created_at"].isoformat(),
        "last_used_at": row["last_used_at"] and row["last_used_at"].isoformat(),
    }


async def _live(session, user_id: int):
    return (
        (
            await session.execute(
                select(api_keys)
                .where(api_keys.c.user_id == user_id, api_keys.c.revoked_at.is_(None))
                .order_by(api_keys.c.created_at)
            )
        )
        .mappings()
        .all()
    )


async def list_keys(session, actor: AuthenticatedActor) -> list[dict]:
    async with session.begin():
        await revalidate_actor(session, actor)
        return [_view(r) for r in await _live(session, actor.user_id)]


async def create(session, actor: AuthenticatedActor, name: str) -> dict:
    """A new key; the response is the only time its secret is shown."""
    token = PREFIX + secrets.token_urlsafe(32)
    async with session.begin():
        await revalidate_actor(session, actor, lock=True)
        if len(await _live(session, actor.user_id)) >= MAX_KEYS:
            raise RejectionError(
                "too_many_keys", "Revoke a key before making another.", 409
            )
        row = (
            (
                await session.execute(
                    insert(api_keys)
                    .values(
                        user_id=actor.user_id,
                        name=name.strip(),
                        digest=digest(token),
                        hint=token[-4:],
                    )
                    .returning(api_keys)
                )
            )
            .mappings()
            .one()
        )
    return {**_view(row), "token": token}


async def revoke(session, actor: AuthenticatedActor, key_uuid: UUID) -> None:
    async with session.begin():
        await revalidate_actor(session, actor, lock=True)
        result = await session.execute(
            update(api_keys)
            .where(
                api_keys.c.uuid == key_uuid,
                api_keys.c.user_id == actor.user_id,
                api_keys.c.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )
        if not result.rowcount:
            raise RejectionError("key_not_found", "No such key.", 404)


async def resolve(sessions, token: str, interface) -> AuthenticatedActor:
    """The actor for a Bearer API key, with when it was last used recorded."""
    if not token.startswith(PREFIX):
        raise invalid_credential()
    async with sessions() as session, session.begin():
        row = (
            (
                await session.execute(
                    update(api_keys)
                    .where(
                        api_keys.c.digest == digest(token),
                        api_keys.c.revoked_at.is_(None),
                    )
                    .values(last_used_at=datetime.now(UTC))
                    .returning(api_keys.c.user_id, api_keys.c.uuid, api_keys.c.digest)
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise invalid_credential()
    return AuthenticatedActor(
        row["user_id"], "api_key", row["uuid"], row["digest"], interface
    )
