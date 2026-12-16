"""Request access, as in Accanto and Koach: anyone signed out may leave an email.

The answer never says whether the email was already listed or allowlisted, so
the form cannot be used to learn who uses Palinsesto. The email is never logged;
only the operator's command prints the list.

Unlike Accanto and Koach, a request never wakes the database. It is appended to
a small inbox file, and `flush` moves the inbox into `access_request` when there
is database work anyway: as the app starts, as it stops for a deploy (which
replaces the release folder holding the file), and when the operator lists
requests.
"""

import json
import os
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from palinsesto.models.access_requests import access_requests
from palinsesto.services.access import RejectionError

# Times of new emails accepted in this process. Palinsesto runs one process per
# deployment, and a restart forgetting them is fine for a spam brake.
accepted: deque[float] = deque()


def request_access(inbox: Path, email: str, *, hourly_limit: int) -> None:
    """Keep `email` once. Past `hourly_limit` new emails an hour, refuse."""
    # A repeat stores nothing, so it is answered the same even at the cap.
    if email in waiting(inbox):
        return
    now = time.monotonic()
    while accepted and accepted[0] <= now - 3600:
        accepted.popleft()
    if len(accepted) >= hourly_limit:
        raise RejectionError(
            "too_many_requests", "Too many requests right now. Try again later.", 429
        )
    inbox.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"email": email, "requested_at": time.time()})
    with inbox.open("a") as file:
        file.write(line + "\n")
    accepted.append(now)


def waiting(inbox: Path) -> list[str]:
    """The emails not yet moved into the database, oldest first."""
    return [entry["email"] for entry in read(inbox) + read(taking(inbox))]


def taking(inbox: Path) -> Path:
    return inbox.with_name(inbox.name + ".taking")


def read(path: Path) -> list[dict]:
    try:
        text = path.read_text()
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in text.splitlines() if line.strip()]


async def flush(sessions, inbox: Path) -> int:
    """Move the inbox into the database. Opens no connection while it is empty.

    The inbox is renamed before it is read, so a request arriving meanwhile
    starts a new inbox. A failed insert leaves the renamed file for next time.
    """
    claimed = taking(inbox)
    if not claimed.exists():
        try:
            os.replace(inbox, claimed)
        except FileNotFoundError:
            return 0
    entries = read(claimed)
    if entries:
        async with sessions() as session, session.begin():
            await session.execute(
                insert(access_requests)
                .values(
                    [
                        {
                            "email": entry["email"],
                            "created_at": datetime.fromtimestamp(
                                entry["requested_at"], UTC
                            ),
                        }
                        for entry in entries
                    ]
                )
                .on_conflict_do_nothing(index_elements=["email"])
            )
    claimed.unlink(missing_ok=True)
    return len(entries)


async def list_requests(sessions):
    async with sessions() as session:
        rows = await session.execute(
            select(access_requests.c.email, access_requests.c.created_at).order_by(
                access_requests.c.id
            )
        )
        return rows.all()
