"""Operator only: list the emails left with Request access, oldest first.

    python -m palinsesto.access_requests

Run in a trusted terminal on the Box, from the release folder, so the emails
stay out of logs and the requests still waiting in its inbox file are saved
first. Prints one JSON line per request. To let someone in, add their email to
OIDC_ALLOWED_EMAILS, redeploy, and provision their identity with
palinsesto.bootstrap (docs/technical/box-operations.md, Adding a new person).
"""

import argparse
import asyncio
import json
from pathlib import Path

from palinsesto.config import settings
from palinsesto.db import async_session, engine
from palinsesto.services.access_requests import flush, list_requests


async def main() -> None:
    try:
        await flush(async_session, Path(settings.access_request_inbox))
        rows = await list_requests(async_session)
    finally:
        await engine.dispose()
    for email, requested_at in rows:
        print(json.dumps({"email": email, "requested_at": requested_at.isoformat()}))


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    asyncio.run(main())
