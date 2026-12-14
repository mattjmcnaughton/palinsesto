"""/readyz on real Postgres: ready on its revision or an expand-only one ahead.

Needs the test database at head, migrated with this checkout's alembic/env.py,
which records the compatible revisions on alembic_version.
"""

import asyncio
import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from palinsesto import db
from palinsesto.routers.health import SCHEMA_REVISION, readyz

URL = os.environ.get("PALINSESTO_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Requires isolated Postgres")

STATE = (
    "SELECT version_num, obj_description('alembic_version'::regclass, 'pg_class')"
    " FROM alembic_version"
)


def test_readiness_follows_the_recorded_expand_chain(monkeypatch):
    assert URL and "test" in URL.rsplit("/", 1)[-1]
    engine = create_async_engine(URL)
    monkeypatch.setattr(db, "async_session", async_sessionmaker(engine))

    async def state(version, comment):
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE alembic_version SET version_num = :v"), {"v": version}
            )
            quoted = "NULL" if comment is None else f"'{comment}'"
            await conn.execute(text(f"COMMENT ON TABLE alembic_version IS {quoted}"))

    async def status():
        return (await readyz()).status_code

    async def scenario():
        async with engine.connect() as conn:
            version, comment = (await conn.execute(text(STATE))).one()
        try:
            # The migration wrote the chain, starting at the database's revision.
            assert version == SCHEMA_REVISION
            assert comment.split()[0] == version
            assert await status() == 200

            await state("9001", f"9001 {SCHEMA_REVISION}")  # expand-only ahead
            assert await status() == 200
            await state("9001", "9001")  # a contract migration ahead
            assert await status() == 503
            await state("9001", None)  # unknown, nothing recorded
            assert await status() == 503
            await state("0001", "0001")  # behind the code
            assert await status() == 503
        finally:
            await state(version, comment)
            await engine.dispose()

    asyncio.run(scenario())
