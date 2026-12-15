"""Job run persistence: start, claim with a lease, settle, release, cancel.

Copied from Accanto (after aleph). The lease and its stale cutoff are both
evaluated on the database clock (`now()`). Only queued runs are claimable. An
expired run reads as interrupted; starting again closes it and queues a new
run. Settling requires a current, unexpired claim.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Float, and_, case, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert

from palinsesto.models import jobs as j

r = j.runs


@dataclass(frozen=True)
class JobRun:
    """A claimed run, as its step handler sees it."""

    id: int
    uuid: UUID
    workspace_id: int
    kind: str
    user_id: int | None
    credential_kind: str | None
    credential_uuid: UUID | None
    claims: int
    steps: int
    counts: dict[str, int]
    cursor: dict


def lease_end(stale_after: float):
    return r.c.claimed_at + func.make_interval(0, 0, 0, 0, 0, 0, stale_after)


def expired(stale_after: float):
    return and_(r.c.state == "running", lease_end(stale_after) <= func.now())


async def start(
    session,
    workspace_id: int,
    kind: str,
    user_id: int | None = None,
    credential: tuple[str, UUID] | None = None,
    *,
    stale_after: float,
):
    """Queue a run, or return the active one for this Workspace and kind.

    Returns (uuid, created). The partial unique index `job_run_active` keeps one
    queued or running run per Workspace and kind, so starting twice is safe.
    """
    await session.execute(
        update(r)
        .where(r.c.workspace_id == workspace_id, r.c.kind == kind, expired(stale_after))
        .values(
            state="failed",
            error_code="interrupted",
            claimed_at=None,
            updated_at=func.now(),
            finished_at=lease_end(stale_after),
        )
    )
    created = await session.scalar(
        pg_insert(r)
        .values(
            workspace_id=workspace_id,
            kind=kind,
            user_id=user_id,
            credential_kind=credential[0] if credential else None,
            credential_uuid=credential[1] if credential else None,
        )
        .on_conflict_do_nothing(
            index_elements=[r.c.workspace_id, r.c.kind],
            # PostgreSQL must infer the partial index even in a generic plan.
            index_where=text("state IN ('queued', 'running')"),
        )
        .returning(r.c.uuid)
    )
    if created is not None:
        return created, True
    active = await session.scalar(
        select(r.c.uuid).where(
            r.c.workspace_id == workspace_id,
            r.c.kind == kind,
            r.c.state.in_(j.ACTIVE),
        )
    )
    return active, False


async def claim(session, kinds) -> JobRun | None:
    """Claim the oldest queued run of these kinds for one step, or None.

    `FOR UPDATE SKIP LOCKED` lets concurrent claimers pass over a row another
    claimer is taking.
    """
    if not kinds:
        return None
    target = (
        select(r.c.id)
        .where(
            r.c.kind.in_(kinds),
            r.c.state == "queued",
            or_(r.c.not_before.is_(None), r.c.not_before <= func.now()),
        )
        .order_by(r.c.updated_at, r.c.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    row = (
        await session.execute(
            update(r)
            .where(r.c.id == target)
            .values(
                state="running",
                claimed_at=func.now(),
                claims=r.c.claims + 1,
                updated_at=func.now(),
            )
            .returning(
                r.c.id,
                r.c.uuid,
                r.c.workspace_id,
                r.c.kind,
                r.c.user_id,
                r.c.credential_kind,
                r.c.credential_uuid,
                r.c.claims,
                r.c.steps,
                r.c.counts,
                r.c.cursor,
            )
        )
    ).one_or_none()
    return JobRun(**row._mapping) if row else None


async def next_due(session, kinds) -> float | None:
    """Seconds until the next queued run of these kinds waiting out a delay
    may be claimed, by the database's clock; None when none waits."""
    if not kinds:
        return None
    return await session.scalar(
        select(
            func.extract("epoch", func.min(r.c.not_before) - func.now()).cast(Float)
        ).where(r.c.kind.in_(kinds), r.c.state == "queued", r.c.not_before > func.now())
    )


async def settle(
    session,
    run: JobRun,
    *,
    stale_after: float,
    counts: dict[str, int],
    state: str,
    cursor: dict | None = None,
    error_code: str | None = None,
    delay: float | None = None,
) -> bool:
    """Record one step's outcome under the claim it ran with.

    state: "queued" (more steps to do; releases the lease), "succeeded" or
    "failed". Counts add to the run's totals; a cursor replaces the stored one.
    A delay in seconds keeps a queued run from being claimed until it passes.
    Returns False, changing nothing, when the lease expired or the claim is no
    longer current.
    """
    current = await session.scalar(
        select(r.c.counts)
        .where(
            r.c.id == run.id,
            r.c.claims == run.claims,
            r.c.state == "running",
            lease_end(stale_after) > func.now(),
        )
        .with_for_update()
    )
    if current is None:
        return False
    total = dict(current)
    for key, value in counts.items():
        total[key] = total.get(key, 0) + value
    values = {
        "state": state,
        "claimed_at": None,
        "steps": r.c.steps + 1,
        "counts": total,
        "error_code": error_code,
        "updated_at": func.now(),
        "finished_at": func.now() if state != "queued" else None,
        "not_before": (
            func.now() + func.make_interval(0, 0, 0, 0, 0, 0, delay) if delay else None
        ),
    }
    if cursor is not None:
        values["cursor"] = cursor
    await session.execute(update(r).where(r.c.id == run.id).values(**values))
    return True


async def release(session, run: JobRun, *, stale_after: float) -> bool:
    """Give up a claim without finishing its step, so it is claimable now.

    Used at shutdown for steps that were cancelled mid-flight. A no-op when the
    claim expired or is no longer current.
    """
    released = await session.scalar(
        update(r)
        .where(
            r.c.id == run.id,
            r.c.claims == run.claims,
            r.c.state == "running",
            lease_end(stale_after) > func.now(),
        )
        .values(state="queued", claimed_at=None, updated_at=func.now())
        .returning(r.c.id)
    )
    return released is not None


async def cancel(session, workspace_id: int, run_uuid: UUID) -> bool:
    """Stop an active run. A step in flight finishes but cannot settle."""
    cancelled = await session.scalar(
        update(r)
        .where(
            r.c.workspace_id == workspace_id,
            r.c.uuid == run_uuid,
            r.c.state.in_(j.ACTIVE),
        )
        .values(
            state="cancelled",
            claimed_at=None,
            updated_at=func.now(),
            finished_at=func.now(),
        )
        .returning(r.c.id)
    )
    return cancelled is not None


def _public(stale_after: float):
    interrupted = expired(stale_after)
    return (
        r.c.uuid,
        r.c.kind,
        case((interrupted, "failed"), else_=r.c.state).label("state"),
        r.c.steps,
        r.c.counts,
        case((interrupted, "interrupted"), else_=r.c.error_code).label("error_code"),
        r.c.created_at,
        r.c.updated_at,
        case((interrupted, lease_end(stale_after)), else_=r.c.finished_at).label(
            "finished_at"
        ),
        r.c.not_before,
        # Where a multi-phase run is, such as "playlists"; null for others.
        r.c.cursor["phase"].astext.label("phase"),
    )


async def latest(session, workspace_id: int, kind: str, *, stale_after: float):
    """Read the latest run, showing expired leases as interrupted without writing."""
    found = await latest_each(session, workspace_id, (kind,), stale_after=stale_after)
    return found.get(kind)


async def latest_each(session, workspace_id: int, kinds, *, stale_after: float):
    """The latest run of each kind, in one statement: {kind: run}."""
    rows = await session.execute(
        select(*_public(stale_after))
        .where(r.c.workspace_id == workspace_id, r.c.kind.in_(kinds))
        .ext(distinct_on(r.c.kind))
        .order_by(r.c.kind, r.c.id.desc())
    )
    return {row.kind: dict(row._mapping) for row in rows}
