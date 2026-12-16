"""Request access: with sign-in, the one write that needs no sign-in.

It opens no database connection; requests wait in a file (services/access_requests).
"""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from palinsesto.dtos.access_requests import AccessRequestInput
from palinsesto.services.access_requests import request_access

router = APIRouter(prefix="/api/access-requests", tags=["Request access"])


@router.post("", status_code=202)
async def create(body: AccessRequestInput, request: Request):
    """Leave an email to ask for a place. The answer is always the same."""
    config = request.app.state.auth_settings
    if not body.website:
        request_access(
            Path(config.access_request_inbox),
            body.email,
            hourly_limit=config.access_requests_per_hour,
        )
    return JSONResponse({"requested": True}, status_code=202)
