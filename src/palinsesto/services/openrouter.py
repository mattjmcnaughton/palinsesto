"""The Maestro's model: one OpenRouter model per User key, zero data retention.

After Accanto's services/openrouter.py. Every request is routed only to
zero-data-retention endpoints that do not collect data. The key is always the
calling User's own provisioned key; there is no shared key, so the provider
never falls back to OPENROUTER_API_KEY from the environment.

Web search and page fetch are OpenRouter server tools on the Exa engine,
billed to the same key; Discover's search prefers the model's own provider
search (DISCOVER_TOOLS). OpenRouter's ZDR routing covers neither Exa nor a
provider's search, which keep their own retention policies, so they are added
only when PRODUCER_WEB_TOOLS is on. Their results reach the model inside
OpenRouter, not through Palinsesto, so the instructions mark them as untrusted.
"""

import hashlib
import json
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from pydantic import SecretStr

if TYPE_CHECKING:
    from pydantic_ai.models import Model

STUB_MODEL_ID = "stub"
# One built model per active key, so each turn does not open a new HTTP pool.
_cache: dict[tuple[str, str, str], Any] = {}
MAX_CACHED = 64

# Server tools appended to every request when web tools are on.
WEB_TOOLS = [
    {
        "type": "openrouter:web_search",
        "parameters": {"engine": "exa", "max_results": 8, "max_uses": 4},
    },
    {
        "type": "openrouter:web_fetch",
        "parameters": {"engine": "exa", "max_uses": 3, "max_content_tokens": 20000},
    },
]
# Discover's search: no page fetch, at most three searches. It prefers the
# model's own provider search, Google Search for Gemini, which follows Google's
# retention rather than Exa's (Matt accepted it on 2026-12-29). On a key with
# a spend limit OpenRouter uses Google only when the workspace allows uncapped
# native search; otherwise, and for a model without its own search, it falls
# back to Exa, held to three searches of five short results.
DISCOVER_TOOLS = [
    {
        "type": "openrouter:web_search",
        "parameters": {
            "engine": "native",
            "allow_uncapped_native": True,
            "max_results": 5,
            "max_uses": 3,
            "max_total_results": 15,
            "max_characters": 1500,
        },
    }
]


class MaestroUnavailableError(Exception):
    """The Maestro cannot run with this configuration; the message is safe."""


def model_id(config) -> str:
    """The configured model, refusing the stub on a public HTTPS origin."""
    chosen = config.producer_model.strip()
    if not chosen:
        raise MaestroUnavailableError("An operator must set PRODUCER_MODEL.")
    if chosen == STUB_MODEL_ID:
        origin = urlsplit(config.browser_origin or "")
        host = origin.hostname or ""
        # Reserved test names only (RFC 2606), never a real public origin.
        local = host in {"localhost", "127.0.0.1"} or host.endswith(".test")
        if origin.scheme == "https" and not local:
            raise MaestroUnavailableError("PRODUCER_MODEL=stub is for tests only.")
    return chosen


def build(name: str, secret: str, server_tools: list[dict]) -> "Model":
    """An OpenRouter model with ZDR routing, and these server tools."""
    from pydantic_ai.models.openrouter import (
        OpenRouterModel,
        OpenRouterModelSettings,
        OpenRouterProviderConfig,
    )
    from pydantic_ai.providers.openrouter import OpenRouterProvider

    class MaestroModel(OpenRouterModel):
        def _get_tool_choice(self, model_settings, model_request_parameters):
            tools, choice = super()._get_tool_choice(
                model_settings, model_request_parameters
            )
            if server_tools:
                tools = [*tools, *server_tools]
            return tools, choice

    return MaestroModel(
        name,
        provider=OpenRouterProvider(api_key=secret),
        settings=OpenRouterModelSettings(
            openrouter_provider=OpenRouterProviderConfig(
                zdr=True, data_collection="deny"
            )
        ),
    )


def resolve_model(
    config,
    key: SecretStr | None,
    *,
    web: bool | None = None,
    server_tools: list[dict] | None = None,
) -> "Model":
    """The model for one User's turn; `key` is their OpenRouter key.

    `web` overrides PRODUCER_WEB_TOOLS, so Sequence never pays for a search.
    `server_tools` replaces the web tools, and is dropped too when web is off.
    """
    from palinsesto.services.stub_model import build_stub_model

    chosen = model_id(config)
    if chosen == STUB_MODEL_ID:
        return build_stub_model()
    if key is None or not key.get_secret_value():
        raise MaestroUnavailableError(
            "You don't have an OpenRouter key yet. Ask the operator for one."
        )
    secret = key.get_secret_value()
    web = bool(config.producer_web_tools) if web is None else web
    tools = (WEB_TOOLS if server_tools is None else server_tools) if web else []
    digest = hashlib.sha256(secret.encode()).hexdigest()
    cached = (chosen, digest, json.dumps(tools, sort_keys=True))
    if cached not in _cache:
        if len(_cache) >= MAX_CACHED:
            _cache.clear()
        _cache[cached] = build(chosen, secret, tools)
    return _cache[cached]


def provider_label(config) -> str:
    """What Settings says about where turns go."""
    try:
        chosen = model_id(config)
    except MaestroUnavailableError:
        return "Not configured"
    if chosen == STUB_MODEL_ID:
        return "Deterministic test model; nothing leaves Palinsesto"
    return f"{chosen} through OpenRouter, zero-data-retention endpoints only"
