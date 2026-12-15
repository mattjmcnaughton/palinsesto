"""Database engine and session configuration."""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from palinsesto.config import settings


class Base(DeclarativeBase):
    """Shared metadata for application models and migrations."""


# Neon suspends after 5 idle minutes and cuts every connection. A pooled
# connection idle for 4 minutes is replaced on checkout instead, so the first
# query after a suspend never lands on a cut one, without a ping per checkout.
engine = create_async_engine(
    settings.database_url, hide_parameters=True, pool_recycle=240
)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield a database session (use as a FastAPI dependency)."""
    async with async_session() as session:
        yield session
