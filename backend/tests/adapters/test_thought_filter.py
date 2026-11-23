"""Bộ lọc kênh suy nghĩ Gemma 4 cho cả stream (`HarnessService`) và non-stream (`OpenAIChatProvider`)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from ktoxz.adapters.llm_registry import LlmSettings
from ktoxz.adapters.octop_harness import HarnessService, HarnessSettings
from ktoxz.adapters.openai_chat import OpenAIChatProvider
from ktoxz.adapters.thought_filter import GemmaThoughtFilter, strip_gemma_thought
from ktoxz.domain.scope import RunScope
from ktoxz.errors import AgentRuntimeError, ModelProviderError


def test_strip_thought_block_at_start() -> None:
    raw = "<|channel>thought\nSuy nghĩ nội bộ 2+3=5<channel|>Kết quả là 5."
    assert strip_gemma_thought(raw) == "Kết quả là 5."


def test_strip_two_consecutive_thought_blocks() -> None:
    raw = (
        "<|channel>thought\n<channel|><|channel>thought\n<channel|>"
        'Hệ thống có bài "Tổng hai số", giới hạn thời gian 1000ms.'
    )
    assert strip_gemma_thought(raw) == 'Hệ thống có bài "Tổng hai số", giới hạn thời gian 1000ms.'


def test_stream_filter_handles_markers_split_across_chunks() -> None:
    chunks = [
        "<|cha",
        "nnel>",
        "thought",
        "\nnháp nội bộ <cha",
        "nnel|>",
        "Phần 1. ",
        "<|channel>",
        "thought\n<chan",
        "nel|>Phần 2.",
    ]
    flt = GemmaThoughtFilter()
    emitted = [flt.feed(c) for c in chunks]
    emitted.append(flt.finish())
    assert "".join(emitted) == "Phần 1. Phần 2."
    assert flt.saw_thought is True


def test_filter_preserves_text_without_thought_and_other_tokens() -> None:
    raw = "Điều kiện a < b và <|channel>final> giữ nguyên <think>abc</think>."
    flt = GemmaThoughtFilter()
    parts = [flt.feed(raw[i : i + 5]) for i in range(0, len(raw), 5)]
    parts.append(flt.finish())
    assert "".join(parts) == raw
    assert flt.saw_thought is False


def test_strip_only_thought_returns_empty() -> None:
    assert strip_gemma_thought("<|channel>thought\nchỉ suy nghĩ<channel|>") == ""


async def test_openai_chat_strips_thought_from_reply() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "google/gemma-4-31B-it",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": '<|channel>thought\n<channel|>{"title": "Bài Tổng hai số"}',
                        }
                    }
                ],
            },
        )

    provider = OpenAIChatProvider(
        "http://vllm.test/v1",
        "google/gemma-4-31B-it",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )
    reply = await provider.chat([{"role": "user", "content": "hi"}], json_mode=True)
    assert reply == '{"title": "Bài Tổng hai số"}'


async def test_openai_chat_raises_clear_error_when_only_thought_returned() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "google/gemma-4-31B-it",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "<|channel>thought\nchỉ suy nghĩ không trả lời<channel|>",
                        }
                    }
                ],
            },
        )

    provider = OpenAIChatProvider(
        "http://vllm.test/v1",
        "google/gemma-4-31B-it",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )
    with pytest.raises(ModelProviderError, match="kênh suy nghĩ"):
        await provider.chat([{"role": "user", "content": "hi"}])


async def test_harness_stream_filters_chunked_thought_and_errors_on_thought_only(tmp_path: Path) -> None:
    class FakeAgent:
        def __init__(self, chunks: list[dict[str, Any]]) -> None:
            self._chunks = chunks

        async def stream(self, req: Any) -> AsyncIterator[dict[str, Any]]:
            for c in self._chunks:
                yield c

    cfg = LlmSettings(provider="openai", base_url="http://vllm.test/v1", model="google/gemma-4-31B-it")
    scope = RunScope(run_id="r1", user_id="u1", thread_id="t1", is_admin=False)

    # Stream có khối thought tách qua nhiều chunk + câu trả lời thật
    svc = HarnessService(HarnessSettings(llm=cfg, workspace=tmp_path), [])
    svc._agent = FakeAgent(  # type: ignore[assignment] - thay thế agent giả cho test đơn vị stream (T3)
        [
            {"type": "token", "content": "<|channel>"},
            {"type": "token", "content": "thought\n"},
            {"type": "token", "content": "<channel|>"},
            {"type": "token", "content": "Trả lời sạch."},
        ]
    )
    tokens: list[str] = []
    async for ev in svc.stream(scope=scope, system_prompt="sys", history=[], user_envelope="hi"):
        if ev.type == "token":
            tokens.append(str(ev.data["text"]))
    assert "".join(tokens) == "Trả lời sạch."

    # Stream chỉ có khối thought, không có nội dung trả lời -> ném lỗi rõ ràng
    svc_empty = HarnessService(HarnessSettings(llm=cfg, workspace=tmp_path), [])
    svc_empty._agent = FakeAgent(  # type: ignore[assignment] - thay thế agent giả cho test đơn vị stream (T3)
        [
            {"type": "token", "content": "<|channel>thought\nnháp"},
            {"type": "token", "content": "<channel|>"},
        ]
    )
    with pytest.raises(AgentRuntimeError, match="kênh suy nghĩ"):
        async for _ in svc_empty.stream(scope=scope, system_prompt="sys", history=[], user_envelope="hi"):
            pass
