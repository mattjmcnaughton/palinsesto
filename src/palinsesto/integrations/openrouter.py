"""OpenRouter key adapter: read a key's spend, and create or delete keys
with the operator's management key. Model calls go through pydantic-ai instead.

Never log, raise or return a key; errors carry fixed codes and messages only.
"""

import time
from dataclasses import dataclass

import httpx
import structlog

log = structlog.get_logger(__name__)
DEFAULT_URL = "https://openrouter.ai/api/v1"
RESETS = ("daily", "weekly", "monthly")


class OpenRouterKeyError(Exception):
    """A failed OpenRouter key request: a safe code, message and HTTP status."""

    def __init__(self, code: str, message: str, status: int):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


@dataclass(frozen=True)
class KeyUsage:
    """USD spend on one key; limit and remaining are None without a limit."""

    daily: float
    weekly: float
    monthly: float
    total: float
    limit: float | None
    remaining: float | None
    reset: str | None

    @classmethod
    def of(cls, data: dict) -> "KeyUsage":
        return cls(
            daily=float(data.get("usage_daily") or 0),
            weekly=float(data.get("usage_weekly") or 0),
            monthly=float(data.get("usage_monthly") or 0),
            total=float(data.get("usage") or 0),
            limit=None if data.get("limit") is None else float(data["limit"]),
            remaining=None
            if data.get("limit_remaining") is None
            else float(data["limit_remaining"]),
            reset=data.get("limit_reset"),
        )


class OpenRouterKeys:
    def __init__(
        self,
        *,
        base_url: str = DEFAULT_URL,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._base = base_url.rstrip("/")
        self._transport = transport

    async def _call(self, operation, method, path, key: str, body=None):
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=20, follow_redirects=False
            ) as client:
                response = await client.request(
                    method,
                    self._base + path,
                    json=body,
                    headers={"Authorization": f"Bearer {key}"},
                )
        except httpx.HTTPError:
            log.warning("openrouter_request_failed", operation=operation)
            raise OpenRouterKeyError(
                "model_key_unavailable", "OpenRouter could not be reached.", 502
            ) from None
        log.info(
            "openrouter_request",
            operation=operation,
            status=response.status_code,
            ms=round((time.monotonic() - started) * 1000),
        )
        if response.status_code in (401, 403):
            raise OpenRouterKeyError(
                "model_key_rejected", "OpenRouter rejected this key.", 422
            )
        if response.status_code == 404 and method == "DELETE":
            return {}
        if response.status_code not in (200, 201):
            raise OpenRouterKeyError(
                "model_key_unavailable", "OpenRouter returned an error.", 502
            )
        try:
            return response.json()
        except ValueError:
            raise OpenRouterKeyError(
                "model_key_unavailable", "OpenRouter returned an unreadable reply.", 502
            ) from None

    async def usage(self, key: str) -> KeyUsage:
        """The spend on this key (GET /key); proves the key works."""
        payload = await self._call("key_usage", "GET", "/key", key)
        if not isinstance(payload.get("data"), dict):
            raise OpenRouterKeyError(
                "model_key_unavailable", "OpenRouter returned an unreadable reply.", 502
            )
        if payload["data"].get("is_management_key") or payload["data"].get(
            "is_provisioning_key"
        ):
            raise OpenRouterKeyError(
                "model_key_rejected",
                "Paste an inference key, not a management key.",
                422,
            )
        return KeyUsage.of(payload["data"])

    async def create(
        self, management_key: str, name: str, limit_usd: float, reset: str | None
    ) -> tuple[str, str]:
        """A new key with a USD spend limit; returns (key, hash). The key is shown
        once by OpenRouter and must be stored encrypted straight away."""
        payload = await self._call(
            "key_create",
            "POST",
            "/keys",
            management_key,
            {"name": name, "limit": limit_usd, "limit_reset": reset},
        )
        try:
            return payload["key"], payload["data"]["hash"]
        except (KeyError, TypeError):
            raise OpenRouterKeyError(
                "model_key_unavailable", "OpenRouter returned an unreadable reply.", 502
            ) from None

    async def delete(self, management_key: str, key_hash: str) -> None:
        await self._call("key_delete", "DELETE", f"/keys/{key_hash}", management_key)
