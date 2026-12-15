"""Import every table so Alembic sees the full metadata."""

from palinsesto.models import (  # noqa: F401
    accounts,
    connections,
    discovery,
    jobs,
    library,
    producer,
    schedules,
    spin_sessions,
)
