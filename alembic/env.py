"""Alembic environment configuration."""

import asyncio
from logging.config import fileConfig

from alembic.script import ScriptDirectory
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_engine_from_config

import palinsesto.models  # noqa: F401
from alembic import context
from palinsesto.config import settings
from palinsesto.db import Base
from palinsesto.schema import compatible_revisions

config = context.config
# ConfigParser treats percent signs as interpolation markers. Database URLs for
# Unix sockets contain percent-encoded paths, so escape them before handing the
# URL to Alembic's configuration object.
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    """Run migrations, then record which builds may run on the new schema."""
    applied = []
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        on_version_apply=lambda *_, **__: applied.append(True),
    )
    with context.begin_transaction():
        context.run_migrations()
        if applied:
            record_compatible_revisions(connection)


def record_compatible_revisions(connection) -> None:
    """Comment on alembic_version with the revisions /readyz accepts (schema.py)."""
    head = connection.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalar_one_or_none()
    revisions = (
        compatible_revisions(ScriptDirectory.from_config(config), head) if head else []
    )
    comment = f"'{' '.join(revisions)}'" if revisions else "NULL"
    connection.execute(text(f"COMMENT ON TABLE alembic_version IS {comment}"))


async def run_async_migrations() -> None:
    """Run migrations against the async application database URL."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
