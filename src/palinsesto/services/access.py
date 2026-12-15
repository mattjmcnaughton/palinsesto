"""Credential resolution and Workspace authorization shared by every adapter.

Two credential kinds: browser sessions, and API keys (services/api_keys.py),
which work only on the tool catalog over REST and MCP. Every service takes an
AuthenticatedActor rather than an HTTP request. `interface` says who acts:
the owner in the browser, the Producer, or an outside agent over MCP or REST.
"""

import hashlib
import secrets
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import insert, select, update

from palinsesto.models.accounts import sessions, workspaces
from palinsesto.models.producer import api_keys


class RejectionError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status: int = 409,
        retry_after: float | None = None,
    ):
        self.code, self.message, self.status = code, message, status
        # Seconds until trying again makes sense, such as Spotify's Retry-After.
        self.retry_after = retry_after
        super().__init__(message)


Interface = Literal["browser", "producer", "mcp", "api"]


@dataclass(frozen=True)
class AuthenticatedActor:
    user_id: int
    credential_kind: Literal["session", "api_key"]
    credential_uuid: UUID
    credential_digest: str = field(repr=False)
    interface: Interface = field(default="browser", compare=False)

    def acting_as(self, interface: Interface) -> "AuthenticatedActor":
        return replace(self, interface=interface)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def invalid_credential():
    return RejectionError(
        "invalid_credential", "Credential is invalid or expired.", 401
    )


async def resolve_actor(session, token: str, *, lock=False) -> AuthenticatedActor:
    """Resolve a browser session secret; the caller owns the transaction."""
    query = select(sessions).where(sessions.c.digest == digest(token))
    if lock:
        query = query.with_for_update()
    record = (await session.execute(query)).mappings().first()
    # Evaluate expiry after waiting for the lock, not before a concurrent logout.
    if (
        not record
        or record["revoked_at"] is not None
        or record["expires_at"] <= datetime.now(UTC)
    ):
        raise invalid_credential()
    return AuthenticatedActor(
        record["user_id"], "session", record["uuid"], record["digest"]
    )


async def revalidate_actor(session, actor: AuthenticatedActor, *, lock=False):
    if actor.credential_kind == "api_key":
        # Checked on every call, so revoking a key stops its agent at once.
        row = (
            (
                await session.execute(
                    select(api_keys).where(api_keys.c.uuid == actor.credential_uuid)
                )
            )
            .mappings()
            .first()
        )
        if (
            not row
            or row["digest"] != actor.credential_digest
            or row["revoked_at"] is not None
        ):
            raise invalid_credential()
        return actor
    query = select(sessions).where(sessions.c.uuid == actor.credential_uuid)
    if lock:
        query = query.with_for_update()
    record = (await session.execute(query)).mappings().first()
    if (
        not record
        or record["digest"] != actor.credential_digest
        or record["revoked_at"] is not None
        or record["expires_at"] <= datetime.now(UTC)
    ):
        raise invalid_credential()
    return actor


async def owned_workspace(
    session, actor: AuthenticatedActor, workspace_uuid: UUID, *, lock=False
):
    """The Workspace row, if the actor owns it. Caller owns the transaction.

    A Workspace has one owner. Someone else's Workspace answers 404, not 403,
    so its existence is not disclosed.
    """
    await revalidate_actor(session, actor)
    query = select(workspaces).where(
        workspaces.c.uuid == workspace_uuid,
        workspaces.c.owner_id == actor.user_id,
    )
    if lock:
        # Writes to one Workspace are serialized on its row.
        query = query.with_for_update()
    row = (await session.execute(query)).mappings().first()
    if row is None:
        raise RejectionError("workspace_not_found", "No such workspace.", 404)
    return row


async def issue_session(session, user_id: int):
    """Issue only after verified identity admission; caller owns the transaction."""
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + timedelta(hours=12)
    reference = await session.scalar(
        insert(sessions)
        .values(user_id=user_id, digest=digest(token), expires_at=expires_at)
        .returning(sessions.c.uuid)
    )
    return {"id": str(reference), "token": token, "expires_at": expires_at}


async def revoke_session(session, actor: AuthenticatedActor):
    async with session.begin():
        await revalidate_actor(session, actor, lock=True)
        await session.execute(
            update(sessions)
            .where(sessions.c.uuid == actor.credential_uuid)
            .values(revoked_at=datetime.now(UTC))
        )
