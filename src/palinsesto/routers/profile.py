"""The public profile page at /p/{handle}, served from disk alone.

It never opens a database connection, reads no cookie and sets none. A page
that is off and an address that never existed give the same plain 404.
"""

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from palinsesto.services import profile

router = APIRouter(tags=["profile"])
limiter = profile.Limiter()
MISSING = {"Cache-Control": "public, max-age=60", "X-Robots-Tag": "noindex"}


def address(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (
        request.client.host if request.client else ""
    )


@router.api_route("/p/{handle}", methods=["GET", "HEAD"], include_in_schema=False)
async def public_page(handle: str, request: Request) -> Response:
    if not limiter.allow(address(request)):
        return PlainTextResponse(
            "Too many requests.", 429, {"Retry-After": "60", **MISSING}
        )
    found = profile.read(handle)
    if found is None:
        return PlainTextResponse("Not found.", 404, MISSING)
    body, headers = found
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="text/html; charset=utf-8", headers=headers)
