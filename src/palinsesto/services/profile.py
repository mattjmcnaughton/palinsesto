"""The public profile as files: written while the database is awake, served
without it.

A desk read or write already holds every record the page needs, so it renders
the page and writes `<dir>/<handle>.html` when it changed. Visitors read only that
file, so they never open a database connection and Neon can stay asleep. A
small record per Workspace remembers its last address, so a page that is turned
off or moved is deleted at once.
"""

import os
import re
import time
from datetime import date
from pathlib import Path
from uuid import UUID

import structlog
from sqlalchemy import select

from palinsesto.config import settings
from palinsesto.domains import profile
from palinsesto.models.accounts import workspaces

log = structlog.get_logger(__name__)
STYLE = re.compile(rb"<style>(.*?)</style>", re.S)


def root() -> Path:
    return Path(settings.public_profile_dir)


def publish(workspace_uuid: UUID | str, data: dict, today: date) -> None:
    """Write the Workspace's page, or delete it while it is off."""
    try:
        page = profile.page(data, data.get("public_profile"), today)
        base = root()
        record = base / "owners" / str(workspace_uuid)
        before = record.read_text() if record.exists() else ""
        if page is None and not before:
            return
        record.parent.mkdir(parents=True, exist_ok=True)
        if before and (page is None or before != page.handle):
            (base / f"{before}.html").unlink(missing_ok=True)
        if page is None:
            record.unlink(missing_ok=True)
            return
        target = base / f"{page.handle}.html"
        if not (target.exists() and target.read_bytes() == page.body):
            write(target, page.body)
        if before != page.handle:
            write(record, page.handle.encode())
    except OSError:
        # The page is a copy; the owner's change already committed.
        log.warning("public_profile_unwritten")


def write(target: Path, body: bytes) -> None:
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(body)
    os.replace(temporary, target)


def read(handle: str) -> tuple[bytes, dict[str, str]] | None:
    """The page's bytes and headers, from disk alone."""
    if not profile.HANDLE.fullmatch(handle):
        return None
    try:
        body = (root() / f"{handle}.html").read_bytes()
    except OSError:
        return None
    style = STYLE.search(body)
    return body, profile.headers(style.group(1) if style else b"", body)


async def publish_all(sessions) -> None:
    """Write every page that is on, once at start: one wake per deploy."""
    from palinsesto.services import desk

    async with sessions() as session, session.begin():
        rows = (
            (
                await session.execute(
                    select(workspaces).where(
                        workspaces.c.public_profile["on"].as_boolean()
                    )
                )
            )
            .mappings()
            .all()
        )
        for workspace in rows:
            data = await desk.load(session, workspace["id"])
            publish(workspace["uuid"], data, desk.today_of(workspace))


class Limiter:
    """At most `limit` pages a minute per address; beyond that, 429."""

    def __init__(self, limit: int = 120):
        self.limit, self.window, self.counts = limit, 0, {}

    def allow(self, address: str) -> bool:
        window = int(time.monotonic() // 60)
        if window != self.window:
            self.window, self.counts = window, {}
        if len(self.counts) > 10_000 and address not in self.counts:
            return False
        self.counts[address] = self.counts.get(address, 0) + 1
        return self.counts[address] <= self.limit
