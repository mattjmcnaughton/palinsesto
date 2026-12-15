"""Background job runs: an in-process runner that advances leased runs.

Copied from Accanto (after aleph's services/lifecycle.py). The FastAPI lifespan
starts one JobRunner and stops it on shutdown. It claims queued job runs
(repositories/jobs.py) on startup, after an enqueue commits (`wake`), when a
step frees a slot, and when a run waiting out a delay falls due. It does not
poll: an idle runner leaves Postgres alone, so Neon can suspend. That holds
for one process per deployment, as on the Box; a run another process queued
waits for this one's next wake.

- A step is one bounded unit of work, such as one page of saved albums. Its
  handler returns counts, a cursor and whether the run is done; otherwise the
  run goes back to queued for its next step, resuming from the cursor.
- The task registry holds a strong reference to every step task, so none is
  garbage-collected mid-flight, and shutdown cancels them all.
- A semaphore (`job_concurrent_steps`) bounds concurrent steps. The permit is
  taken before the claim, so a claimed run never waits while its lease ages.
- A step cancelled by shutdown releases its claim. A crashed process cannot;
  after `job_stale_after` seconds the run reads as interrupted and starting it
  again queues a new run. Work already saved stays, so handlers must be safe
  to repeat.

A job owner adds a kind by adding a handler to the runner's handlers and
starting runs with repositories.jobs.start. Logs carry the kind, run UUID,
outcome, error code, counts and ms only.
"""

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from dataclasses import dataclass, field
from typing import Any

import structlog

from palinsesto.repositories import jobs
from palinsesto.repositories.jobs import JobRun

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class Step:
    """One step's outcome: counts to add, where to resume, and whether it is done."""

    counts: dict[str, int] = field(default_factory=dict)
    done: bool = True
    cursor: dict | None = None
    # Seconds before the next step may run, such as a provider's Retry-After.
    delay: float | None = None


class StepError(Exception):
    """A step that cannot continue, with a fixed code stored on the run."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


StepHandler = Callable[[JobRun], Awaitable[Step]]


class TaskRegistry:
    """Strong references to spawned tasks; cancelled together at shutdown."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()

    def spawn(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def __len__(self) -> int:
        return len(self._tasks)

    async def join(self) -> None:
        """Wait for every task, including ones spawned while waiting."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def cancel_all(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class JobRunner:
    """The runner loop, its task registry and its step limit."""

    def __init__(self, config, sessions, handlers: Mapping[str, StepHandler]):
        self.config, self.sessions = config, sessions
        self.handlers = dict(handlers)
        self.registry = TaskRegistry()
        self.slots = asyncio.Semaphore(config.job_concurrent_steps)
        self._wake = asyncio.Event()
        self._loop: asyncio.Task[Any] | None = None

    def wake(self) -> None:
        """Ask this process to check the durable queue; coalesce pending signals."""
        self._wake.set()

    async def start(self) -> None:
        if self._loop is not None:
            raise RuntimeError("JobRunner already started")
        self._loop = asyncio.create_task(self.run_forever())

    async def stop(self) -> None:
        """Stop claiming first, then cancel steps in flight (they release)."""
        if self._loop is not None:
            self._loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop
            self._loop = None
        await self.registry.cancel_all()

    async def run_forever(self) -> None:
        if not self.handlers:
            return
        while True:
            # Clear before hitting Postgres: a commit during the scan must
            # still cause another pass, even if this scan sees an empty queue.
            self._wake.clear()
            wait = self.config.job_poll_interval
            try:
                await self.tick()
                async with self.sessions() as session:
                    wait = await jobs.next_due(session, list(self.handlers))
            except Exception as error:  # one bad pass must not stop the loop
                log.warning("job_runner_failed", error=type(error).__name__)
            # Sleep until the next delayed run is due, or until woken; with
            # nothing waiting, only a wake. Postgres hears nothing meanwhile,
            # so an idle Neon compute can suspend.
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(wait):
                    await self._wake.wait()

    async def tick(self) -> int:
        """Claim and dispatch runs while step permits are free; returns how many."""
        dispatched = 0
        while self.handlers and not self.slots.locked():
            await self.slots.acquire()
            try:
                async with self.sessions() as session, session.begin():
                    run = await jobs.claim(session, list(self.handlers))
            except BaseException:
                self.slots.release()
                raise
            if run is None:
                self.slots.release()
                break
            self.registry.spawn(self._step(run))
            dispatched += 1
        return dispatched

    async def _step(self, run: JobRun) -> None:
        started = time.perf_counter()
        try:
            state, counts, cursor, code, delay = "failed", {}, None, None, None
            try:
                async with asyncio.timeout(self.config.job_step_timeout):
                    step = await self.handlers[run.kind](run)
                state = "succeeded" if step.done else "queued"
                counts = {str(k): int(v) for k, v in step.counts.items()}
                cursor = step.cursor
                delay = step.delay
            except TimeoutError:
                code = "step_timeout"
            except StepError as error:
                code = error.code
            except Exception as error:
                code = "step_failed"
                log.warning("job_step_error", kind=run.kind, run_id=str(run.uuid),
                            error=type(error).__name__)  # fmt: skip
            async with self.sessions() as session, session.begin():
                settled = await jobs.settle(
                    session,
                    run,
                    stale_after=self.config.job_stale_after,
                    counts=counts,
                    state=state,
                    cursor=cursor,
                    error_code=code,
                    delay=delay,
                )
            log.info(
                "job_step",
                kind=run.kind,
                run_id=str(run.uuid),
                outcome=state if settled else "superseded",
                code=code,
                counts=counts,
                ms=round((time.perf_counter() - started) * 1000),
            )
        except asyncio.CancelledError:
            await self._release(run)
            log.info("job_step", kind=run.kind, run_id=str(run.uuid),
                     outcome="released")  # fmt: skip
            raise
        finally:
            self.slots.release()
            self.wake()

    async def _release(self, run: JobRun) -> None:
        """Best effort: if this fails, the lease expires and the user can retry."""
        with contextlib.suppress(Exception):
            async with asyncio.timeout(5):
                async with self.sessions() as session, session.begin():
                    await jobs.release(
                        session, run, stale_after=self.config.job_stale_after
                    )
