"""Adapter chấm bài: kiểm cấu trúc kết quả và đổi lỗi mạng (fake transport, không gọi mạng)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from ktoxz.adapters.testgen_judge import (
    VALID_VERDICTS,
    JudgeClientSettings,
    TestgenJudgeClient,
)
from ktoxz.config import Settings
from ktoxz.domain.judging import TestSpec, score_submission
from ktoxz.errors import JudgePayloadTooLarge, JudgeRequestError, JudgeUnavailable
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


@pytest.mark.parametrize("verdict", sorted(VALID_VERDICTS))
async def test_evaluate_accepts_all_seven_verdicts(verdict: str) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "mode": "ONLINE_JUDGE",
                "contractVersion": "1.1",
                "verdict": verdict,
                "results": [
                    {
                        "id": "t1",
                        "verdict": verdict,
                        "stdout": "3" if verdict == "AC" else "",
                        "stderr": "err" if verdict != "AC" else "",
                        "elapsedMs": 12,
                        "memoryKb": 1024,
                    }
                ],
            },
        )

    payload = await _evaluate(_client(httpx.MockTransport(handle)))
    assert payload["contractVersion"] == "1.1"
    assert payload["results"][0]["verdict"] == verdict
    outcome = score_submission([TestSpec("t1", 1, 10)], payload)
    assert outcome.verdict == verdict
    assert outcome.score == (10 if verdict == "AC" else 0)


@pytest.mark.parametrize(
    "ce_payload",
    [
        {"mode": "ONLINE_JUDGE", "compileError": "SyntaxError: legacy without results"},
        {"mode": "ONLINE_JUDGE", "compileError": "SyntaxError: legacy empty results", "results": []},
        {
            "mode": "ONLINE_JUDGE",
            "contractVersion": "1.1",
            "verdict": "CE",
            "compileError": "main.cpp:1:1: error: expected ';'",
            "results": [
                {
                    "id": "t1",
                    "verdict": "CE",
                    "stdout": "",
                    "stderr": "compilation failed",
                    "elapsedMs": 0,
                    "memoryKb": None,
                }
            ],
        },
    ],
    ids=["legacy-no-results", "legacy-empty-results", "v1.1-ce"],
)
async def test_evaluate_accepts_legacy_and_v11_ce_formats(ce_payload: dict[str, Any]) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ce_payload)

    payload = await _evaluate(_client(httpx.MockTransport(handle)))
    outcome = score_submission([TestSpec("t1", 1, 10)], payload)
    assert outcome.verdict == "CE"
    assert outcome.score == 0
    assert outcome.compile_output == ce_payload["compileError"]


@pytest.mark.parametrize(
    "bad_body",
    [
        {"mode": "ONLINE_JUDGE", "contractVersion": "1.1", "verdict": "AC"},
        {"mode": "ONLINE_JUDGE", "contractVersion": "1.1", "verdict": "CE", "compileError": "err"},
        {
            "mode": "ONLINE_JUDGE",
            "contractVersion": "1.1",
            "verdict": "AC",
            "results": [{"id": "wrong-id", "verdict": "AC", "stdout": "", "stderr": "", "elapsedMs": 1}],
        },
        {
            "mode": "ONLINE_JUDGE",
            "contractVersion": "1.1",
            "verdict": "UNKNOWN",
            "results": [{"id": "t1", "verdict": "AC", "stdout": "", "stderr": "", "elapsedMs": 1}],
        },
        {
            "mode": "ONLINE_JUDGE",
            "results": [{"id": "t1", "verdict": "AC", "stdout": "", "stderr": "", "elapsedMs": True}],
        },
        {
            "mode": "ONLINE_JUDGE",
            "results": [
                {"id": "t1", "verdict": "AC", "stdout": "", "stderr": "", "elapsedMs": 1, "memoryKb": -5}
            ],
        },
    ],
    ids=[
        "missing-results",
        "v11-ce-missing-results",
        "wrong-test-id",
        "unknown-top-verdict",
        "bool-elapsed-ms",
        "negative-memory-kb",
    ],
)
async def test_evaluate_rejects_invalid_protocol_payloads(bad_body: dict[str, Any]) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=bad_body)

    with pytest.raises(JudgeUnavailable):
        await _evaluate(_client(httpx.MockTransport(handle)))


async def test_evaluate_reorders_results_by_request_id() -> None:
    tests = [JudgeTest("t1", "1 2\n", "3\n"), JudgeTest("t2", "3 4\n", "7\n")]

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "mode": "ONLINE_JUDGE",
                "contractVersion": "1.1",
                "verdict": "WA",
                "results": [
                    {
                        "id": "t2",
                        "verdict": "WA",
                        "stdout": "8",
                        "stderr": "",
                        "elapsedMs": 4,
                        "memoryKb": 10,
                    },
                    {
                        "id": "t1",
                        "verdict": "AC",
                        "stdout": "3",
                        "stderr": "",
                        "elapsedMs": 2,
                        "memoryKb": 10,
                    },
                ],
            },
        )

    payload = await _client(httpx.MockTransport(handle)).evaluate(
        language="python3",
        source="print(3)",
        time_limit_ms=1000,
        memory_limit_mb=256,
        checker_type="token",
        tests=tests,
    )
    assert [row["id"] for row in payload["results"]] == ["t1", "t2"]


@pytest.mark.parametrize(
    "infra_body",
    [
        {
            "mode": "ONLINE_JUDGE",
            "contractVersion": "1.1",
            "verdict": "INFRA",
            "results": [{"id": "t1", "verdict": "AC", "stdout": "", "stderr": "", "elapsedMs": 1}],
        },
        {
            "mode": "ONLINE_JUDGE",
            "contractVersion": "1.1",
            "verdict": "RE",
            "results": [
                {"id": "t1", "verdict": "INFRA", "stdout": "", "stderr": "docker err", "elapsedMs": 1}
            ],
        },
    ],
    ids=["top-level-infra", "per-test-infra"],
)
async def test_evaluate_maps_infra_verdict_to_judge_unavailable(infra_body: dict[str, Any]) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=infra_body)

    with pytest.raises(JudgeUnavailable, match="INFRA"):
        await _evaluate(_client(httpx.MockTransport(handle)))


async def test_evaluate_retries_503_with_retry_after_then_succeeds() -> None:
    calls = 0
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, headers={"Retry-After": "2"}, json={"detail": "judge is busy"})
        return httpx.Response(
            200,
            json={
                "mode": "ONLINE_JUDGE",
                "contractVersion": "1.1",
                "verdict": "AC",
                "results": [
                    {
                        "id": "t1",
                        "verdict": "AC",
                        "stdout": "3",
                        "stderr": "",
                        "elapsedMs": 5,
                        "memoryKb": 128,
                    }
                ],
            },
        )

    client = TestgenJudgeClient(
        "http://judge.test",
        "k",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        config=JudgeClientSettings(busy_max_attempts=3, busy_max_wait_seconds=10.0),
        sleep=fake_sleep,
    )
    payload = await _evaluate(client)
    assert payload["verdict"] == "AC"
    assert calls == 2
    assert slept == [2.0]


async def test_evaluate_503_exhausts_configured_attempts() -> None:
    calls = 0
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, headers={"Retry-After": "2"}, text="judge is busy")

    client = TestgenJudgeClient(
        "http://judge.test",
        "k",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        config=JudgeClientSettings(busy_max_attempts=4, busy_max_wait_seconds=60.0),
        sleep=fake_sleep,
    )
    with pytest.raises(JudgeUnavailable, match="503"):
        await _evaluate(client)
    assert calls == 4
    assert slept == [2.0, 2.0, 2.0]


async def test_evaluate_503_stops_when_wait_budget_exceeded() -> None:
    calls = 0
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, headers={"Retry-After": "4"}, text="judge is busy")

    client = TestgenJudgeClient(
        "http://judge.test",
        "k",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        config=JudgeClientSettings(busy_max_attempts=10, busy_max_wait_seconds=5.0),
        sleep=fake_sleep,
    )
    with pytest.raises(JudgeUnavailable, match="vượt giới hạn"):
        await _evaluate(client)
    assert calls == 2
    assert slept == [4.0]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Retry-After": "not-a-number"},
        {"Retry-After": "0"},
        {"Retry-After": "-3"},
        {"Retry-After": "nan"},
    ],
    ids=["missing", "non-numeric", "zero", "negative", "nan"],
)
async def test_evaluate_503_missing_or_invalid_retry_after_uses_default(headers: dict[str, str]) -> None:
    calls = 0
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, headers=headers, text="judge is busy")
        return httpx.Response(
            200,
            json={
                "mode": "ONLINE_JUDGE",
                "contractVersion": "1.1",
                "verdict": "AC",
                "results": [{"id": "t1", "verdict": "AC", "stdout": "3", "stderr": "", "elapsedMs": 5}],
            },
        )

    client = TestgenJudgeClient(
        "http://judge.test",
        "k",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        config=JudgeClientSettings(retry_after_default_seconds=3.5, busy_max_attempts=3),
        sleep=fake_sleep,
    )
    await _evaluate(client)
    assert slept == [3.5]


async def test_evaluate_rejects_oversized_test_before_sending() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    client = TestgenJudgeClient(
        "http://judge.test",
        "k",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        config=JudgeClientSettings(max_test_bytes=4, max_request_bytes=1024),
    )
    with pytest.raises(JudgePayloadTooLarge, match="mỗi test") as exc_info:
        await client.evaluate(
            language="python3",
            source="print(1)",
            time_limit_ms=1000,
            memory_limit_mb=256,
            checker_type="token",
            tests=[JudgeTest("t1", "éé", "a")],  # 5 UTF-8 bytes > 4
        )
    assert isinstance(exc_info.value, JudgeRequestError)
    assert not isinstance(exc_info.value, JudgeUnavailable)
    assert calls == 0


async def test_evaluate_rejects_oversized_request_before_sending() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    client = TestgenJudgeClient(
        "http://judge.test",
        "k",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        config=JudgeClientSettings(max_test_bytes=1024, max_request_bytes=120),
    )
    with pytest.raises(JudgePayloadTooLarge, match="toàn request") as exc_info:
        await _evaluate(client)
    assert isinstance(exc_info.value, JudgeRequestError)
    assert not isinstance(exc_info.value, JudgeUnavailable)
    assert calls == 0


@pytest.mark.parametrize(
    ("status_code", "expected_exc"),
    [
        (400, JudgeRequestError),
        (413, JudgePayloadTooLarge),
        (422, JudgeRequestError),
    ],
)
async def test_evaluate_maps_bad_request_4xx_without_retry(
    status_code: int, expected_exc: type[JudgeRequestError]
) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, json={"detail": "bad request"})

    with pytest.raises(expected_exc) as exc_info:
        await _evaluate(_client(httpx.MockTransport(handle)))
    assert not isinstance(exc_info.value, JudgeUnavailable)
    assert exc_info.value.status_code == status_code
    assert calls == 1


@pytest.mark.parametrize("status_code", [401, 403, 500, 502])
async def test_evaluate_maps_infra_and_auth_statuses_to_unavailable_without_retry(status_code: int) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, text="error")

    with pytest.raises(JudgeUnavailable):
        await _evaluate(_client(httpx.MockTransport(handle)))
    assert calls == 1


async def test_evaluate_does_not_retry_network_error() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("slow")

    with pytest.raises(JudgeUnavailable):
        await _evaluate(_client(httpx.MockTransport(handle)))
    assert calls == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("busy_max_attempts", 0),
        ("busy_max_wait_seconds", -1.0),
        ("retry_after_default_seconds", 0.0),
        ("max_test_bytes", 0),
        ("max_request_bytes", -10),
        ("languages_timeout_seconds", float("nan")),
    ],
)
def test_judge_client_settings_rejects_invalid_values(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        JudgeClientSettings.model_validate({field: value})


def test_judge_client_settings_from_app_settings() -> None:
    settings = Settings(
        api_host="127.0.0.1",
        web_origin="http://test",
        admin_password="password123",
        database_url="postgresql+asyncpg://u:p@localhost:5433/db",
        ollama_base_url="http://ollama.invalid",
        chat_model="test-model",
        testgen_api_url="http://testgen.invalid",
        judge_busy_max_attempts=7,
        judge_busy_max_wait_seconds=45.0,
        judge_retry_after_default_seconds=1.5,
        judge_max_test_bytes=8 * 1024 * 1024,
        judge_max_request_bytes=32 * 1024 * 1024,
    )
    cfg = JudgeClientSettings.from_settings(settings)
    assert cfg.busy_max_attempts == 7
    assert cfg.busy_max_wait_seconds == 45.0
    assert cfg.retry_after_default_seconds == 1.5
    assert cfg.max_test_bytes == 8 * 1024 * 1024
    assert cfg.max_request_bytes == 32 * 1024 * 1024
