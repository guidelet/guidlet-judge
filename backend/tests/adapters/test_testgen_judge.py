"""Adapter chấm bài: kiểm cấu trúc kết quả và đổi lỗi mạng (fake transport, không gọi mạng)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from ktoxz.adapters.testgen_judge import TestgenJudgeClient
from ktoxz.errors import JudgeUnavailable
from ktoxz.ports import JudgeTest

TESTS = [JudgeTest("t1", "1 2\n", "3\n")]


def _client(transport: httpx.MockTransport) -> TestgenJudgeClient:
    return TestgenJudgeClient("http://judge.test", "k", client=httpx.AsyncClient(transport=transport))


async def _evaluate(client: TestgenJudgeClient) -> dict[str, Any]:
    return await client.evaluate(
        language="python",
        source="print(3)",
        time_limit_ms=1000,
        memory_limit_mb=256,
        checker_type="token",
        tests=TESTS,
    )


async def test_evaluate_sends_tests_and_returns_validated_payload() -> None:
    seen: dict[str, Any] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        seen["key"] = request.headers.get("X-API-Key")
        return httpx.Response(
            200,
            json={
                "mode": "ONLINE_JUDGE",
                "results": [{"id": "t1", "verdict": "AC", "stdout": "3", "stderr": "", "elapsedMs": 5}],
            },
        )

    payload = await _evaluate(_client(httpx.MockTransport(handle)))
    assert payload["results"][0]["verdict"] == "AC"
    assert seen["checkerType"] == "TOKEN"
    assert seen["key"] == "k"
    assert seen["tests"] == [{"id": "t1", "input_text": "1 2\n", "expected_output": "3\n"}]


async def test_evaluate_rejects_bad_verdict() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "mode": "ONLINE_JUDGE",
                "results": [{"id": "t1", "verdict": "??", "stdout": "", "stderr": "", "elapsedMs": 5}],
            },
        )

    with pytest.raises(JudgeUnavailable):
        await _evaluate(_client(httpx.MockTransport(handle)))


async def test_languages_retries_then_raises_on_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("down")

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr("ktoxz.adapters.http_retry.asyncio.sleep", no_sleep)
    with pytest.raises(JudgeUnavailable):
        await _client(httpx.MockTransport(handle)).languages()
    assert calls == 3
