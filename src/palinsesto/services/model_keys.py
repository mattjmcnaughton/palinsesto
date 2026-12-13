"""Each User's own OpenRouter key, which pays for their Producer turns.

As in Aleph and Accanto: the operator provisions a key with a spend limit
through OpenRouter's management API (`python -m palinsesto.model_keys`), and
it is stored sealed with Fernet under CONNECTION_SECRET_KEY. Nobody pastes a
key into Palinsesto, and there is no shared key: without one a real model is
refused. The key is decrypted only to build a model or read its spend, never
returned, logged or put in an error; Settings shows its last four characters.
"""

from decimal import Decimal
from uuid import UUID

import structlog
from cryptography.fernet import InvalidToken
from pydantic import SecretStr
from sqlalchemy import delete, insert, select

from palinsesto.integrations.openrouter import (
    RESETS,
    OpenRouterKeyError,
    OpenRouterKeys,
)
from palinsesto.models.accounts import workspaces
from palinsesto.models.producer import model_keys
from palinsesto.services.access import RejectionError
from palinsesto.services.spotify import cipher

log = structlog.get_logger(__name__)
DEFAULT_LIMIT_USD = Decimal("10")
DEFAULT_RESET = "monthly"


def client(config, transport=None) -> OpenRouterKeys:
    return OpenRouterKeys(base_url=config.openrouter_api_url, transport=transport)


def rejection(error: OpenRouterKeyError) -> RejectionError:
    return RejectionError(error.code, error.message, error.status)


async def row_of(session, user_id: int):
    query = select(model_keys).where(model_keys.c.user_id == user_id)
    return (await session.execute(query)).mappings().first()


async def key_for(session, user_id: int, config) -> SecretStr | None:
    """The User's key inside the caller's transaction, or None."""
    row = await row_of(session, user_id)
    if row is None:
        return None
    try:
        return SecretStr(
            cipher(config.connection_secret_key).decrypt(row["ciphertext"]).decode()
        )
    except InvalidToken:
        raise RejectionError(
            "model_key_unreadable",
            "Your OpenRouter key can no longer be read. Ask for a new one.",
            409,
        ) from None


def view(row) -> dict:
    """What Settings shows: never the key, only its last four characters."""
    if row is None:
        return {"state": "missing"}
    return {
        "state": "provisioned",
        "hint": row["hint"],
        "limit_usd": None if row["limit_usd"] is None else str(row["limit_usd"]),
        "limit_reset": row["limit_reset"],
    }


async def usage(key: SecretStr, config, transport=None) -> dict:
    """Spend on the key, read live from OpenRouter; nothing is stored."""
    try:
        spend = await client(config, transport).usage(key.get_secret_value())
    except OpenRouterKeyError as error:
        raise rejection(error) from None
    return {
        "usd_today": spend.daily,
        "usd_month": spend.monthly,
        "limit_usd": spend.limit,
        "remaining_usd": spend.remaining,
        "limit_reset": spend.reset,
    }


# Operator commands -------------------------------------------------------------


def _management(config) -> str:
    key = config.openrouter_management_key.get_secret_value()
    if not key:
        raise RejectionError(
            "management_key_unconfigured",
            "Set OPENROUTER_MANAGEMENT_KEY to provision keys.",
            503,
        )
    return key


async def _owner(session, workspace_uuid: UUID) -> int:
    owner = await session.scalar(
        select(workspaces.c.owner_id).where(workspaces.c.uuid == workspace_uuid)
    )
    if owner is None:
        raise RejectionError("workspace_not_found", "No such workspace.", 404)
    return owner


async def provision(
    session,
    workspace_uuid: UUID,
    limit_usd: Decimal,
    reset: str | None,
    config,
    transport=None,
) -> dict:
    """Create a key in OpenRouter with this spend limit for the Workspace owner."""
    if reset is not None and reset not in RESETS:
        raise RejectionError("invalid_reset", "Reset is daily, weekly or monthly.", 422)
    if limit_usd < 0:
        raise RejectionError("invalid_limit", "The limit cannot be negative.", 422)
    management = _management(config)
    fernet = cipher(config.connection_secret_key)
    async with session.begin():
        user_id = await _owner(session, workspace_uuid)
        if await row_of(session, user_id):
            raise RejectionError(
                "model_key_exists", "That User already has an OpenRouter key.", 409
            )
    keys = client(config, transport)
    try:
        key, key_hash = await keys.create(
            management, f"palinsesto {workspace_uuid}", float(limit_usd), reset
        )
    except OpenRouterKeyError as error:
        raise rejection(error) from None
    try:
        async with session.begin():
            await session.execute(
                insert(model_keys).values(
                    user_id=user_id,
                    ciphertext=fernet.encrypt(key.encode()).decode(),
                    hint=key[-4:],
                    openrouter_hash=key_hash,
                    limit_usd=limit_usd,
                    limit_reset=reset,
                )
            )
    except Exception:
        # Nothing stored it, so nothing would ever revoke it.
        await keys.delete(management, key_hash)
        raise
    log.info("model_key_provisioned")
    return {"hint": key[-4:], "limit_usd": str(limit_usd), "limit_reset": reset}


async def revoke(session, workspace_uuid: UUID, config, transport=None) -> dict:
    """Delete the owner's key in OpenRouter, then here."""
    management = _management(config)
    async with session.begin():
        row = await row_of(session, await _owner(session, workspace_uuid))
    if row is None:
        raise RejectionError("model_key_missing", "That User has no key.", 404)
    try:
        await client(config, transport).delete(management, row["openrouter_hash"])
    except OpenRouterKeyError as error:
        raise rejection(error) from None
    async with session.begin():
        await session.execute(delete(model_keys).where(model_keys.c.id == row["id"]))
    log.info("model_key_revoked")
    return {"revoked": True}
