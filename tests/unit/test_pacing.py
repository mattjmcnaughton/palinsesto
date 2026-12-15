"""The shared pacer keeps one service's calls apart, as its terms require."""

import asyncio
import time

import httpx
import pytest

from palinsesto.integrations.pacing import Pacer, SourceError, polite_get


def run(pacer, handler, calls, interval):
    seen: list[float] = []

    def record(request):
        seen.append(time.monotonic())
        assert request.headers["user-agent"] == "Test/1 ( test@example.test )"
        return handler(request)

    async def go():
        transport = httpx.MockTransport(record)
        return await asyncio.gather(
            *(
                polite_get(
                    pacer,
                    "musicbrainz",
                    "op",
                    "https://mb.test/x",
                    params={},
                    user_agent="Test/1 ( test@example.test )",
                    interval=interval,
                    transport=transport,
                )  # fmt: skip
                for _ in range(calls)
            ),
            return_exceptions=True,
        )

    return asyncio.run(go()), seen


def test_concurrent_calls_are_spaced_by_the_interval():
    results, seen = run(Pacer(), lambda r: httpx.Response(200, json={}), 3, 0.2)
    assert all(r.status_code == 200 for r in results)
    gaps = [b - a for a, b in zip(seen, seen[1:], strict=False)]
    assert all(gap >= 0.19 for gap in gaps), gaps


def test_retry_after_is_honoured_then_busy():
    answers = iter([httpx.Response(503, headers={"Retry-After": "0.3"})] * 4)
    [result], seen = run(Pacer(), lambda r: next(answers), 1, 0.0)
    assert isinstance(result, SourceError) and result.code == "busy"
    assert len(seen) == 4
    assert all(b - a >= 0.29 for a, b in zip(seen, seen[1:], strict=False))


def test_a_passing_server_error_is_retried():
    answers = iter([httpx.Response(500), httpx.Response(200, json={})])
    [result], seen = run(Pacer(), lambda r: next(answers), 1, 0.0)
    assert result.status_code == 200 and len(seen) == 2


def test_a_dropped_connection_is_retried_after_the_interval():
    def drop(request):
        raise httpx.ConnectError("reset", request=request)

    answers = iter([drop, drop, lambda r: httpx.Response(200, json={})])
    [result], seen = run(Pacer(), lambda r: next(answers)(r), 1, 0.2)
    assert result.status_code == 200 and len(seen) == 3
    assert all(b - a >= 0.19 for a, b in zip(seen, seen[1:], strict=False))


def test_a_connection_that_keeps_dropping_is_unavailable():
    def drop(request):
        raise httpx.ReadTimeout("slow", request=request)

    [result], seen = run(Pacer(), drop, 1, 0.0)
    assert isinstance(result, SourceError) and result.code == "unavailable"
    assert len(seen) == 4


@pytest.mark.parametrize("status", [400, 404])
def test_other_answers_return_once(status):
    [result], seen = run(Pacer(), lambda r: httpx.Response(status), 1, 0.0)
    assert result.status_code == status and len(seen) == 1
