"""The public profile as files: written while the database is awake, served
without it.

A desk read or write already holds every record the page needs, so it renders
the page and writes `<dir>/<handle>.html` when it changed. Visitors read only that
file, so they never open a database connection and Neon can stay asleep. A
small record per Workspace remembers its last address, so a page that is turned
off or moved is deleted at once.

Covers are copies too: the first publish that shows an album fetches its cover
once (Spotify's image server or the Cover Art Archive, never Spotify's API),
saves it as a small JPEG under `covers/`, and writes the page again with it.
Visitors load covers from Palinsesto alone.
"""

import asyncio
import os
import re
import time
from datetime import date
from io import BytesIO
from pathlib import Path
from uuid import UUID

import httpx
import structlog
from PIL import Image
from sqlalchemy import select

from palinsesto.config import settings
from palinsesto.domains import profile
from palinsesto.models.accounts import workspaces

log = structlog.get_logger(__name__)
STYLE = re.compile(rb"<style>(.*?)</style>", re.S)
# Where covers may come from; the Cover Art Archive redirects to archive.org.
COVER_HOSTS = ("i.scdn.co", "coverartarchive.org", ".archive.org")
COVER_BYTES = 5_000_000
COVER_SIDE = 160
# Tests swap in a fake transport.
cover_transport: httpx.AsyncBaseTransport | None = None
fetching: dict[str, asyncio.Task] = {}
# Covers that failed once; tried again after the next start.
failed: set[str] = set()


def root() -> Path:
    return Path(settings.public_profile_dir)


def publish(workspace_uuid: UUID | str, data: dict, today: date) -> None:
    """Write the Workspace's page, or delete it while it is off."""
    try:
        base = root()
        saved = frozenset(p.stem for p in (base / "covers").glob("*.jpg"))
        page = profile.page(data, data.get("public_profile"), today, saved)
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
        key = str(workspace_uuid)
        wanted = {k: v for k, v in page.wanted.items() if k not in failed}
        if wanted and key not in fetching:
            task = asyncio.get_running_loop().create_task(
                fetch_covers(wanted, key, data, today)
            )
            fetching[key] = task
            task.add_done_callback(lambda _: fetching.pop(key, None))
    except OSError:
        # The page is a copy; the owner's change already committed.
        log.warning("public_profile_unwritten")


async def fetch_covers(wanted: dict[str, str], key: str, data: dict, today: date):
    """Save each wanted cover, then write the page again from the same records,
    so the database is not read again."""
    (root() / "covers").mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(
        transport=cover_transport, timeout=10, follow_redirects=True
    ) as client:
        for name, url in wanted.items():
            try:
                image = await cover(client, url)
                write(root() / "covers" / f"{name}.jpg", image)
            except Exception:  # noqa: BLE001 - a cover that fails stays a colour
                failed.add(name)
                log.info("public_profile_cover_unsaved")
    # Still registered, so this publish starts no second fetch.
    publish(key, data, today)


def allowed(url: httpx.URL) -> bool:
    host = url.host or ""
    return url.scheme == "https" and any(
        host == h or (h.startswith(".") and host.endswith(h)) for h in COVER_HOSTS
    )


async def cover(client: httpx.AsyncClient, url: str) -> bytes:
    """The cover as a small JPEG, decoded and drawn again so only pixels remain."""
    if not allowed(httpx.URL(url)):
        raise ValueError("cover_host")
    async with client.stream("GET", url) as response:
        if not allowed(response.url) or response.status_code != 200:
            raise ValueError("cover_unavailable")
        body = b""
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > COVER_BYTES:
                raise ValueError("cover_too_large")
    with Image.open(BytesIO(body)) as source:
        if source.width * source.height > 25_000_000:
            raise ValueError("cover_too_large")
        image = source.convert("RGB")
    image.thumbnail((COVER_SIDE, COVER_SIDE))
    out = BytesIO()
    image.save(out, "JPEG", quality=82)
    return out.getvalue()


def read_cover(name: str) -> bytes | None:
    if not profile.COVER.fullmatch(name):
        return None
    try:
        return (root() / "covers" / f"{name}.jpg").read_bytes()
    except OSError:
        return None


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

    def __init__(self, limit: int = 300):
        self.limit, self.window, self.counts = limit, 0, {}

    def allow(self, address: str) -> bool:
        window = int(time.monotonic() // 60)
        if window != self.window:
            self.window, self.counts = window, {}
        if len(self.counts) > 10_000 and address not in self.counts:
            return False
        self.counts[address] = self.counts.get(address, 0) + 1
        return self.counts[address] <= self.limit
