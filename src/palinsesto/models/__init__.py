"""Import every table so Alembic sees the full metadata."""

from palinsesto.models import (  # noqa: F401
    access_requests,
    accounts,
    connections,
    discovery,
    jobs,
    library,
    maestro,
    schedules,
    spin_sessions,
)
