"""Browser login lifecycle and current account metadata."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert, select

from palinsesto.domains.candidates import Rules
from palinsesto.models.accounts import login_transactions, users, workspaces
from palinsesto.services.access import (
    RejectionError,
    digest,
    issue_session,
    revalidate_actor,
)
from palinsesto.services.desk import stored_rules

DEFAULT_TIME_ZONE = "America/New_York"


def csrf_token(token, config):
    return hmac.new(
        config.browser_csrf_secret.get_secret_value().encode(),
        token.encode(),
        hashlib.sha256,
    ).hexdigest()


async def begin_login(session):
    state, binding, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    async with session.begin():
        await session.execute(
            delete(login_transactions).where(
                login_transactions.c.expires_at <= datetime.now(UTC)
            )
        )
        await session.execute(
            insert(login_transactions).values(
                state_digest=digest(state),
                binding_digest=digest(binding),
                nonce=nonce,
                verifier=verifier,
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
        )
    return state, binding, nonce, verifier


async def consume_login(session, state, binding):
    async with session.begin():
        row = (
            (
                await session.execute(
                    delete(login_transactions)
                    .where(
                        login_transactions.c.state_digest == digest(state),
                        login_transactions.c.binding_digest == digest(binding),
                    )
                    .returning(login_transactions)
                )
            )
            .mappings()
            .first()
        )
    # Consumption commits even if provider or admission subsequently rejects.
    if not row or row["expires_at"] <= datetime.now(UTC):
        raise RejectionError(
            "invalid_login", "Sign-in expired or is invalid. Start again.", 401
        )
    return row


async def admit_identity(session, claims, config):
    """Admit a verified, allowlisted email whose identity an operator provisioned.

    As in Accanto there are two gates: the email allowlist, and a User row for
    the exact issuer and subject, created by ``python -m palinsesto.bootstrap``.
    Matching email never links or creates accounts.
    """
    if (
        claims.get("iss") != config.oidc_issuer
        or claims.get("email_verified") is not True
        or claims.get("email") not in config.oidc_allowed_emails
    ):
        raise RejectionError(
            "identity_not_admitted", "This identity is not admitted.", 403
        )
    async with session.begin():
        user = await session.scalar(
            select(users.c.id).where(
                users.c.issuer == config.oidc_issuer,
                users.c.subject == claims["sub"],
            )
        )
        if user is None:
            raise RejectionError(
                "identity_setup_required",
                "An operator must provision this identity before sign-in.",
                403,
            )
        return await issue_session(session, user)


async def provision(session, issuer, subject, *, name="My library", time_zone=None):
    """A User and the Workspace they own. Caller owns the transaction."""
    user = await session.scalar(
        insert(users).values(issuer=issuer, subject=subject).returning(users.c.id)
    )
    await session.execute(
        insert(workspaces).values(
            owner_id=user,
            name=name,
            time_zone=time_zone or DEFAULT_TIME_ZONE,
            policy=stored_rules(Rules()),
        )
    )
    return user


async def account_metadata(session, actor):
    async with session.begin():
        await revalidate_actor(session, actor)
        # One query: every page load waits on this before it can read the desk.
        workspace = (
            (
                await session.execute(
                    select(workspaces, users.c.uuid.label("user_uuid"))
                    .join(users, users.c.id == workspaces.c.owner_id)
                    .where(workspaces.c.owner_id == actor.user_id)
                )
            )
            .mappings()
            .one()
        )
        return {
            "user": {"id": str(workspace["user_uuid"])},
            "workspace": {
                "id": str(workspace["uuid"]),
                "name": workspace["name"],
                "time_zone": workspace["time_zone"],
            },
        }
