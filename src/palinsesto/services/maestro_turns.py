"""Maestro turns: admit, run, stream, settle. After Accanto's services/agent.py.

admit() checks everything before the first byte: a browser session, the
Workspace, the daily message cap, the User's OpenRouter key and one reply at a
time per User. start() runs the agent with the model injected, in its own task
that outlives the connection, and records SSE frames; each tool call opens its
own short database session, so no transaction spans a model call. settle()
stores both messages in one transaction; a failed turn stores nothing.

Logs carry tool names, timings, token counts and error codes only: never
prompts, replies or tool results.
"""

import asyncio
import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from pydantic import SecretStr
from pydantic_ai import UsageLimits
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    UserPromptPart,
)
from pydantic_ai.run import AgentRunResultEvent

from palinsesto.agents.maestro import (
    MaestroDeps,
    ToolRejectedError,
    ToolSpec,
    build_maestro,
)
from palinsesto.domains.candidates import short_date
from palinsesto.repositories import desk as desk_repo
from palinsesto.repositories import maestro as repo
from palinsesto.services import model_keys
from palinsesto.services.access import (
    AuthenticatedActor,
    RejectionError,
    owned_workspace,
)
from palinsesto.services.maestro import (
    RETENTION_DAYS,
    browser_only,
    memory_view,
    proposal_view,
)
from palinsesto.services.openrouter import (
    STUB_MODEL_ID,
    MaestroUnavailableError,
    model_id,
    resolve_model,
)
from palinsesto.services.spotify import spotify_turn
from palinsesto.services.tools import CATALOG, ToolContext, call, tune

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
log = structlog.get_logger(__name__)

REQUEST_LIMIT = 12
MAX_MESSAGE = 4000
HISTORY_TURNS = 10
HEARTBEAT_SECONDS = 15
RETRYABLE = {"invalid_arguments"}


def sse_event(name: str, data: dict) -> str:
    import json

    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def specs() -> list[ToolSpec]:
    return [
        ToolSpec(t.name, t.description, t.input.model_json_schema())
        for t in CATALOG.values()
    ]


def session_label(on_desk, today) -> str:
    """The open session as the Maestro reads it: "Week 50" for one
    copied from a week, else its day, such as "Monday 14 Dec"."""
    day = on_desk["starts_on"] if on_desk else today
    return (on_desk and on_desk["name"]) or f"{day:%A} {short_date(day)}"


def history(rows) -> list[ModelMessage]:
    """Stored turns as plain text; tool results are never stored or replayed."""
    result: list[ModelMessage] = []
    for row in rows:
        if row["role"] == "owner":
            result.append(ModelRequest(parts=[UserPromptPart(content=row["content"])]))
        elif result:
            result.append(ModelResponse(parts=[TextPart(content=row["content"])]))
    if result and isinstance(result[-1], ModelRequest):
        result.pop()
    return result


class TurnError(Exception):
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


@dataclass
class Turn:
    actor: AuthenticatedActor
    workspace_uuid: UUID
    workspace_id: int
    content: str
    deps: dict
    prior: list
    key: SecretStr | None


@dataclass(eq=False)
class Run:
    frames: list[str] = field(default_factory=list)
    finished: bool = False
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None

    def put(self, frame: str | None) -> None:
        if self.finished:
            return
        if frame is None:
            self.finished = True
        else:
            self.frames.append(frame)
        self.wake.set()
        self.wake = asyncio.Event()


class MaestroTurns:
    """One per application: holds the in-flight claims."""

    def __init__(
        self, config, sessions, spotify, sources, *, model_resolver=resolve_model
    ):
        # spotify() and sources(): read per turn so tests can swap them.
        self.config, self.sessions, self.spotify = config, sessions, spotify
        self.sources = sources
        self.resolve_model = model_resolver
        # Each User's turn still running: its Workspace and the owner's words,
        # so a drawer opened mid-turn shows it waiting.
        self.in_flight: dict[int, tuple[UUID, str]] = {}
        self.agent = build_maestro(specs())

    async def admit(self, actor, workspace_uuid: UUID, content: str) -> Turn:
        browser_only(actor)
        content = content.strip()
        if not content:
            raise RejectionError("empty_message", "Write a message first.", 422)
        if len(content) > MAX_MESSAGE:
            raise RejectionError(
                "message_too_long", "Messages are limited to 4,000 characters.", 422
            )
        now = datetime.now(UTC)
        async with self.sessions() as session, session.begin():
            workspace = await owned_workspace(session, actor, workspace_uuid)
            sent = await repo.owner_messages_since(
                session, actor.user_id, now - timedelta(days=1)
            )
            if sent >= self.config.producer_daily_messages:
                raise RejectionError(
                    "daily_limit", "That's today's messages. Try again tomorrow.", 429
                )
            key = await model_keys.key_for(session, actor.user_id, self.config)
            await repo.purge_conversations(
                session, actor.user_id, now - timedelta(days=RETENTION_DAYS)
            )
            row = await repo.latest_conversation(
                session, actor.user_id, workspace["id"]
            )
            prior = (
                await repo.messages_of(session, row["id"], HISTORY_TURNS * 2)
                if row
                else []
            )
            tuned = await tune(session, workspace["id"])
            kept = await repo.memories_of(session, actor.user_id, ("kept",))
            on_desk = await desk_repo.open_session(session, workspace["id"])
        try:
            chosen = model_id(self.config)
            if key is None and chosen != STUB_MODEL_ID:
                raise RejectionError(
                    "model_key_required",
                    "You don't have an OpenRouter key yet. Ask the operator for one.",
                    403,
                )
            self.resolve_model(self.config, key)
        except MaestroUnavailableError as error:
            raise RejectionError("producer_unavailable", str(error), 503) from None
        if actor.user_id in self.in_flight:
            raise RejectionError(
                "reply_in_progress", "Wait for the current reply to finish.", 409
            )
        self.in_flight[actor.user_id] = (workspace_uuid, content)
        today = desk_repo.today_in(workspace["time_zone"], now)
        return Turn(
            actor=actor.acting_as("producer"),
            workspace_uuid=workspace_uuid,
            workspace_id=workspace["id"],
            content=content,
            deps={
                "workspace_name": workspace["name"],
                "today": today,
                "session": session_label(on_desk, today),
                "guidance": tuned.pop("guidance", ""),
                "brief": on_desk["brief"] if on_desk else "",
                "tune": tuned,
                "memories": tuple(m["text"] for m in kept),
                "web_tools": bool(self.config.producer_web_tools),
            },
            prior=history(prior),
            key=key,
        )

    def pending(self, actor, workspace_uuid: UUID) -> str | None:
        """The owner's message of their turn still running here, if any."""
        held = self.in_flight.get(actor.user_id)
        return held[1] if held and held[0] == workspace_uuid else None

    def start(self, turn: Turn) -> Run:
        run = Run()
        run.task = asyncio.create_task(self._produce(turn, run))
        run.task.add_done_callback(lambda _: self._release(turn, run))
        return run

    def _release(self, turn: Turn, run: Run) -> None:
        run.put(None)
        self.in_flight.pop(turn.actor.user_id, None)

    async def follow(self, run: Run) -> AsyncIterator[str]:
        """The run's frames as they come, with a heartbeat while none arrive.
        Closing it leaves the turn running to the end."""
        sent = 0
        while True:
            while sent < len(run.frames):
                yield run.frames[sent]
                sent += 1
            if run.finished:
                return
            try:
                await asyncio.wait_for(run.wake.wait(), timeout=HEARTBEAT_SECONDS)
            except TimeoutError:
                yield ": ping\n\n"

    async def _produce(self, turn: Turn, run: Run) -> None:
        started = time.perf_counter()
        try:
            with spotify_turn():
                text, drafted, usage = await self._run(turn, run)
            conversation = await self._settle(turn, text, drafted)
            run.put(sse_event("done", {"conversation_id": conversation}))
            log.info(
                "maestro_turn",
                outcome="success",
                ms=round((time.perf_counter() - started) * 1000),
                **usage,
            )
        except TurnError as error:
            log.warning("maestro_turn", outcome="failure", code=error.code)
            run.put(sse_event("error", {"code": error.code, "message": error.message}))
        except Exception as error:
            log.warning("maestro_turn", outcome="failure", error=type(error).__name__)
            run.put(
                sse_event(
                    "error",
                    {"code": "internal_error", "message": "The reply didn't come."},
                )
            )

    async def _run(self, turn: Turn, run: Run):
        drafted: list[dict] = []
        context = ToolContext(
            self.sessions,
            turn.actor,
            turn.workspace_uuid,
            self.spotify(),
            self.sources(),
        )

        async def call_tool(name: str, arguments: dict) -> dict:
            run.put(sse_event("tool", {"name": name, "status": "started"}))
            started = time.perf_counter()
            try:
                result = await call(context, name, arguments)
            except RejectionError as error:
                log.info("maestro_tool", tool=name, code=error.code)
                run.put(sse_event("tool", {"name": name, "status": "failed"}))
                if error.status == 401 or error.code == "workspace_not_found":
                    raise TurnError("session_expired", "Sign in again.") from None
                raise ToolRejectedError(
                    error.code, error.message, retry=error.code in RETRYABLE
                ) from None
            log.info(
                "maestro_tool",
                tool=name,
                ms=round((time.perf_counter() - started) * 1000),
            )
            run.put(sse_event("tool", {"name": name, "status": "done"}))
            await self._announce(turn, result, drafted, run)
            return result

        deps = MaestroDeps(**turn.deps, call=call_tool)
        streamed: list[str] = []
        text = None
        usage: dict = {}
        try:
            async with (
                asyncio.timeout(self.config.producer_reply_timeout),
                self.agent.run_stream_events(
                    turn.content,
                    deps=deps,
                    message_history=turn.prior,
                    model=self.resolve_model(self.config, turn.key),
                    usage_limits=UsageLimits(request_limit=REQUEST_LIMIT),
                ) as events,
            ):
                async for event in events:
                    delta = _text_of(event)
                    if streamed and isinstance(event, PartStartEvent) and delta:
                        delta = "\n\n" + delta
                    if delta:
                        streamed.append(delta)
                        run.put(sse_event("delta", {"text": delta}))
                    elif isinstance(event, AgentRunResultEvent):
                        text = "".join(streamed).strip() or str(event.result.output)
                        spent = event.result.usage
                        usage = {
                            "requests": spent.requests,
                            "input_tokens": spent.input_tokens,
                            "output_tokens": spent.output_tokens,
                        }
        except TurnError:
            raise
        except TimeoutError:
            raise TurnError("timeout", "The reply took too long. Try again.") from None
        except UsageLimitExceeded:
            raise TurnError(
                "too_many_steps", "That needed too many steps. Ask something narrower."
            ) from None
        except Exception as error:
            log.warning("maestro_model_failed", error=type(error).__name__)
            raise TurnError("upstream_error", "The model did not answer.") from None
        if text is None:
            raise TurnError("upstream_error", "The model did not answer.")
        return text, drafted, usage

    async def _announce(self, turn: Turn, result: dict, drafted: list, run: Run):
        """Send a card for each proposal or memory a tool drafted."""
        async with self.sessions() as session:
            if proposal := result.get("proposal_id"):
                row = await repo.proposal(session, turn.workspace_id, UUID(proposal))
                if row:
                    drafted.append({"kind": "proposal", "id": proposal})
                    run.put(sse_event("proposal", proposal_view(row)))
            if memory := result.get("memory_id"):
                row = await repo.memory(session, turn.actor.user_id, UUID(memory))
                if row:
                    drafted.append({"kind": "memory", "id": memory})
                    run.put(sse_event("memory", memory_view(row)))

    async def _settle(self, turn: Turn, text: str, drafted: list) -> str:
        async with self.sessions() as session, session.begin():
            # A session revoked during the turn stores nothing.
            await owned_workspace(session, turn.actor, turn.workspace_uuid, lock=True)
            return await repo.append_turn(
                session,
                turn.actor.user_id,
                turn.workspace_id,
                datetime.now(UTC),
                turn.content,
                text,
                drafted,
            )


def _text_of(event) -> str:
    if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
        return event.part.content
    if isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
        return event.delta.content_delta
    return ""
