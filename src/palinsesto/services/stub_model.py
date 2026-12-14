"""Deterministic stand-in model for tests and local work (PRODUCER_MODEL=stub).

A pydantic-ai FunctionModel that reads the owner's latest message and this
run's tool results and calls real catalog tools. It never sees a network, and
a public HTTPS origin refuses it (services/openrouter.model_id).

Behaviors, keyed on the owner's message:
- `[tool NAME {json}]` calls that tool with those arguments, then quotes the
  result as JSON.
- "pick" reads search_library and proposes the first album that is not a Pick.
- "remember ..." proposes the rest of the message as a memory.
- "[fail]" fails mid-stream after one delta.
- anything else: a short fixed reply.

Non-streamed runs with an output tool (the Monday prep, agents/prep.py) pick
the first three numbered options, each with a fixed reason. A Discover prompt
(agents/discover.py) gets DISCOVER_LEADS: one album the fake MusicBrainz knows
and one it doesn't, plus DISCOVER_ASKED when it carries the owner's ask.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import (
    AgentInfo,
    DeltaToolCall,
    DeltaToolCalls,
    FunctionModel,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from pydantic_ai.messages import ModelMessage

TOOL = re.compile(r"\[tool (\w+) (\{.*\})\]", re.DOTALL)
FAIL = "[fail]"
REPLY = "I'm the test Producer. Ask me for a pick."


class StubModelError(RuntimeError):
    pass


def _latest_prompt(messages: list[ModelMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                    return part.content
    return ""


def _results(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    """Tool results since the latest owner message."""
    found: list[ToolReturnPart] = []
    for message in reversed(messages):
        if isinstance(message, ModelRequest):
            if any(isinstance(p, UserPromptPart) for p in message.parts):
                break
            found = [p for p in message.parts if isinstance(p, ToolReturnPart)] + found
    return found


def _content(part: ToolReturnPart) -> dict:
    return part.content if isinstance(part.content, dict) else {}


def _call(name: str, args: dict) -> DeltaToolCalls:
    return {0: DeltaToolCall(name=name, json_args=json.dumps(args))}


async def _stream(
    messages: list[ModelMessage], _info: AgentInfo
) -> AsyncIterator[str | DeltaToolCalls]:
    prompt = _latest_prompt(messages)
    results = _results(messages)
    if FAIL in prompt:
        yield "Starting"
        raise StubModelError("stub failure")
    if match := TOOL.search(prompt):
        if not results:
            yield _call(match.group(1), json.loads(match.group(2)))
            return
        yield json.dumps(results[-1].content, sort_keys=True)
        return
    if "pick" in prompt.lower():
        if not results:
            yield _call("search_library", {})
            return
        if len(results) == 1:
            albums = _content(results[0]).get("albums", [])
            choice = next((a for a in albums if not a["is_pick"]), None)
            if choice:
                yield _call(
                    "propose_pick",
                    {
                        "album_id": choice["album_id"],
                        "reason": "From your Library. Never logged.",
                    },
                )
                return
            yield "Every album in your Library is already a Pick."
            return
        outcome = _content(results[-1])
        if outcome.get("proposed"):
            yield "I proposed one Pick. Apply or dismiss it below."
        else:
            yield f"I couldn't propose it: {outcome.get('error', 'unknown')}."
        return
    if prompt.lower().startswith("remember "):
        if not results:
            yield _call("propose_memory", {"text": prompt[len("remember ") :]})
            return
        yield "I proposed that as a memory. Keep it if it's right."
        return
    yield REPLY


OPTION = re.compile(r"^(\d+)\. ", re.MULTILINE)
DISCOVER_LEADS = [
    {
        "artist": "Calder Moss",
        "title": "Night Ferry",
        "year": 2026,
        "reason": "The Test Review calls it warm afrobeat, like Tidal Lamps.",
        "source": "The Test Review",
        "url": "https://reviews.example.test/night-ferry",
    },
    {
        "artist": "Ivo Lantern",
        "title": "Glass Choir",
        "year": 2026,
        "reason": "An album no database has heard of.",
        "source": "The Test Review",
        "url": "https://reviews.example.test/glass-choir",
    },
]
# The period and ListenBrainz seeds an answer to the owner's ask names.
DISCOVER_ASKED: dict = {}


def _respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    prompt = _latest_prompt(messages)
    if "<discover>" in prompt:
        draft = {"albums": DISCOVER_LEADS}
        if "<ask>" in prompt:
            draft |= DISCOVER_ASKED
        return ModelResponse(parts=[TextPart(content=json.dumps(draft))])
    if not info.output_tools:
        return ModelResponse(parts=[TextPart(content=REPLY)])
    options = [int(n) for n in OPTION.findall(_latest_prompt(messages))][:3]
    draft = {
        "note": "A test prep sheet.",
        "picks": [
            {"option": n, "reason": f"From the prep sheet, option {n}."}
            for n in options
        ],
    }
    return ModelResponse(
        parts=[ToolCallPart(info.output_tools[0].name, json.dumps(draft))]
    )


def build_stub_model() -> FunctionModel:
    return FunctionModel(_respond, stream_function=_stream, model_name="stub")
