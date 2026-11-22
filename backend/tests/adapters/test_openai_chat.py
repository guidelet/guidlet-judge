"""Adapter OpenAI-compatible (`OpenAIChatProvider`): payload, retry, lỗi, check (fake transport, T3)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from ktoxz.adapters.openai_chat import OpenAIChatProvider
from ktoxz.errors import ModelProviderError

MESSAGES = [{"role": "user", "content": "Xin chào"}]


def _provider(
    transport: httpx.MockTransport,
    *,
    api_key: SecretStr | str = "",
    max_attempts: int = 3,
    sleep: Any = None,
) -> OpenAIChatProvider:
    async def no_sleep(_: float) -> None:
        return None

    return OpenAIChatProvider(
        "http://vllm.test/v1",
        "google/gemma-4-31B-it",
        api_key=api_key,
        max_attempts=max_attempts,
        client=httpx.AsyncClient(transport=transport),
        sleep=sleep or no_sleep,
    )


@pytest.mark.parametrize(
    ("api_key", "json_mode", "expect_auth"),
    [
        (SecretStr("secret-token"), True, "Bearer secret-token"),
        (SecretStr(""), False, None),
    ],
    ids=["with-key-and-json-mode", "without-key-plain"],
)
async def test_chat_sends_expected_payload_and_headers(
    api_key: SecretStr, json_mode: bool, expect_auth: str | None
) -> None:
    seen_body: dict[str, Any] = {}
    seen_auth: str | None = None
    seen_path = ""

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal seen_auth, seen_path
        seen_path = request.url.path
        seen_auth = request.headers.get("authorization")
        seen_body.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "cmpl-1",
                "model": "google/gemma-4-31B-it",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
            },
        )

    provider = _provider(httpx.MockTransport(handle), api_key=api_key)
    reply = await provider.chat(MESSAGES, temperature=0.35, max_tokens=256, json_mode=json_mode)

    assert reply == "ok"
    assert seen_path == "/v1/chat/completions"
    assert seen_auth == expect_auth
    assert seen_body["model"] == "google/gemma-4-31B-it"
    assert seen_body["messages"] == MESSAGES
    assert seen_body["temperature"] == 0.35
    assert seen_body["max_tokens"] == 256
    if json_mode:
        assert seen_body["response_format"] == {"type": "json_object"}
    else:
        assert "response_format" not in seen_body


async def test_chat_retries_5xx_then_raises_transient() -> None:
    calls = 0
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="loading model")

    provider = _provider(httpx.MockTransport(handle), max_attempts=3, sleep=fake_sleep)
    with pytest.raises(ModelProviderError, match="503") as exc_info:
        await provider.chat(MESSAGES)
    assert exc_info.value.transient is True
    assert calls == 3
    assert slept == [0.5, 1.0]


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: httpx.ReadTimeout("timed out"),
        lambda: httpx.ConnectError("connection refused"),
    ],
    ids=["timeout", "connection-refused"],
)
async def test_chat_retries_timeout_and_connect_error_then_raises_transient(exc_factory: Any) -> None:
    calls = 0
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise exc_factory()

    provider = _provider(httpx.MockTransport(handle), max_attempts=2, sleep=fake_sleep)
    with pytest.raises(ModelProviderError, match="Model chưa sẵn sàng") as exc_info:
        await provider.chat(MESSAGES)
    assert exc_info.value.transient is True
    assert calls == 2
    assert slept == [0.5]


async def test_chat_succeeds_after_transient_503() -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, text="warming up")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "ready"}}]},
        )

    reply = await _provider(httpx.MockTransport(handle), max_attempts=3).chat(MESSAGES)
    assert reply == "ready"
    assert calls == 2


@pytest.mark.parametrize("status_code", [400, 404])
async def test_chat_does_not_retry_400_or_404(status_code: int) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, json={"error": {"message": "bad"}})

    with pytest.raises(ModelProviderError) as exc_info:
        await _provider(httpx.MockTransport(handle), max_attempts=3).chat(MESSAGES)
    assert exc_info.value.transient is False
    assert calls == 1


@pytest.mark.parametrize(
    "response_body",
    [
        {"choices": [{"message": {"role": "assistant", "content": ""}}]},
        {"choices": [{"message": {"role": "assistant", "content": "   "}}]},
        {"choices": [{"message": {"role": "assistant", "content": None}}]},
        {"choices": []},
    ],
    ids=["empty-string", "whitespace-only", "null-content", "empty-choices"],
)
async def test_chat_rejects_empty_content(response_body: dict[str, Any]) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=response_body)

    with pytest.raises(ModelProviderError, match="rỗng"):
        await _provider(httpx.MockTransport(handle), max_attempts=3).chat(MESSAGES)


async def test_check_returns_true_when_model_present() -> None:
    seen_auth: str | None = None

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal seen_auth
        seen_auth = request.headers.get("authorization")
        assert request.url.path == "/v1/models"
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [{"id": "other-model"}, {"id": "google/gemma-4-31B-it"}],
            },
        )

    ok = await _provider(httpx.MockTransport(handle), api_key=SecretStr("k123")).check()
    assert ok is True
    assert seen_auth == "Bearer k123"


@pytest.mark.parametrize(
    "response_or_exc",
    [
        httpx.Response(200, json={"object": "list", "data": [{"id": "different/model"}]}),
        httpx.Response(503, text="starting"),
        httpx.ConnectError("connection refused"),
    ],
    ids=["model-missing", "http-503", "connection-refused"],
)
async def test_check_returns_false_when_model_missing_or_unavailable(response_or_exc: Any) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if isinstance(response_or_exc, Exception):
            raise response_or_exc
        return response_or_exc

    ok = await _provider(httpx.MockTransport(handle)).check()
    assert ok is False
