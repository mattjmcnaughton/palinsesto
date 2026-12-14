"""Import every table so Alembic sees the full metadata."""

from palinsesto.models import (  # noqa: F401
    accounts,
    catalog,
    connections,
    discovery,
    jobs,
    producer,
    schedules,
    spin_sessions,
    weeks,
)
