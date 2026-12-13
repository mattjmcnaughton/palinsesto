"""Operator commands for each User's OpenRouter key. Run on the Box:

    python -m palinsesto.model_keys provision <workspace-id>
    python -m palinsesto.model_keys provision <workspace> --limit-usd 5 --reset weekly
    python -m palinsesto.model_keys revoke <workspace-id>

provision creates a key in OpenRouter with OPENROUTER_MANAGEMENT_KEY, limited to
that many USD per reset period ($10 a month by default; --reset none for a
one-off amount), and gives it to the Workspace's owner. The key is stored
sealed and never printed: the output shows its last four characters and limit.
revoke deletes it in OpenRouter and here.
"""

import argparse
import asyncio
import json
import sys
from decimal import Decimal
from uuid import UUID

from palinsesto.config import settings
from palinsesto.db import async_session, engine
from palinsesto.services import model_keys
from palinsesto.services.access import RejectionError


async def run(args) -> int:
    try:
        async with async_session() as session:
            if args.command == "provision":
                result = await model_keys.provision(
                    session,
                    args.workspace,
                    args.limit_usd,
                    None if args.reset == "none" else args.reset,
                    settings,
                )
            else:
                result = await model_keys.revoke(session, args.workspace, settings)
    except RejectionError as error:
        print(json.dumps({"error": error.code, "message": error.message}))
        return 1
    finally:
        await engine.dispose()
    print(json.dumps(result))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    provision = commands.add_parser("provision", help="Create and assign a key")
    provision.add_argument("workspace", type=UUID)
    provision.add_argument(
        "--limit-usd", type=Decimal, default=model_keys.DEFAULT_LIMIT_USD
    )
    provision.add_argument(
        "--reset",
        choices=["daily", "weekly", "monthly", "none"],
        default=model_keys.DEFAULT_RESET,
    )
    revoke = commands.add_parser("revoke", help="Delete the owner's key")
    revoke.add_argument("workspace", type=UUID)
    sys.exit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
