"""Health check endpoints."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from palinsesto.schema import accepts

router = APIRouter(tags=["health"])

# Bump deliberately when adopting a new schema; rollback compatibility must be
# assessed before changing this contract. Connectivity alone cannot admit traffic.
# A database ahead of it by expand-only migrations is still ready (schema.py).
SCHEMA_REVISION = "0029"


@router.get("/healthz")
async def healthz() -> dict:
    """Liveness probe."""
    return {"status": "ok"}


@router.get("/readyz")
async def readyz() -> JSONResponse:
    """Database connectivity and a schema this build can run on.

    Provider compatibility and browser/MCP configuration are separate release gates.
    """
    from sqlalchemy import text

    from palinsesto.db import async_session

    try:
        async with async_session() as session:
            result = await session.execute(
                text(
                    "SELECT version_num,"
                    " obj_description('alembic_version'::regclass, 'pg_class')"
                    " FROM alembic_version"
                )
            )
            revision, comment = result.one_or_none() or (None, None)
            if not accepts(SCHEMA_REVISION, revision, comment):
                return JSONResponse(
                    {"status": "not ready", "database": "schema incompatible"},
                    status_code=503,
                )
    except Exception:
        return JSONResponse(
            {"status": "not ready", "database": "unreachable"}, status_code=503
        )
    return JSONResponse({"status": "ready"})
