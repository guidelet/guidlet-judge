"""Port (giao diện) giữa domain/service và adapter hạ tầng (A1).

Service chỉ phụ thuộc các Protocol này; adapter thật nằm trong `ktoxz.adapters`,
fake cho test cài cùng Protocol (T3).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from ktoxz.domain.scope import RunScope

# Any: giá trị JSON tùy ý từ dịch vụ ngoài hoặc cột JSON; nơi đọc tự kiểm cấu trúc.
JsonDict = dict[str, Any]
"""Payload JSON từ dịch vụ ngoài; được kiểm cấu trúc tại adapter trước khi dùng."""


@dataclass(frozen=True)
class JudgeTest:
    id: str
    input_text: str
    expected_output: str


class JudgeGateway(Protocol):
    """Chấm bài qua dịch vụ ngoài.

    Lỗi hạ tầng/giao thức ném `JudgeUnavailable`; request sai hoặc vượt giới hạn kích thước
    ném `JudgeRequestError` (hoặc lớp con `JudgePayloadTooLarge`).
    """

    async def languages(self) -> list[dict[str, str]]: ...

    async def evaluate(
        self,
        *,
        language: str,
        source: str,
        time_limit_ms: int,
        memory_limit_mb: int,
        checker_type: str,
        tests: Sequence[JudgeTest],
    ) -> JsonDict: ...

    async def aclose(self) -> None: ...


class TestgenGateway(Protocol):
    """Đọc dữ liệu sinh testcase. Lỗi ném `TestgenUnavailable`."""

    async def list_generation_jobs(self, limit: int = 20) -> list[JsonDict]: ...

    async def get_generation_job(self, job_id: str) -> JsonDict | None: ...

    async def get_certified_suite(self, chat_id: str) -> JsonDict | None: ...

    async def list_chats(self, limit: int = 20) -> list[JsonDict]: ...

    async def aclose(self) -> None: ...


class ChatModel(Protocol):
    """Gọi model chat phụ trợ (đặt tiêu đề, health check). Lỗi ném `ModelProviderError`."""

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str: ...

    async def check(self) -> bool: ...

    async def close(self) -> None: ...


@dataclass
class AgentEvent:
    """Sự kiện đã chuẩn hóa từ agent runtime."""

    type: str  # token | tool_started | tool_finished | usage | done
    data: JsonDict = field(default_factory=dict)


class AgentRuntime(Protocol):
    """Chạy một lượt agent có tool. Lỗi ném `AgentRuntimeError`."""

    def stream(
        self,
        *,
        scope: RunScope,
        system_prompt: str,
        history: list[dict[str, str]],
        user_envelope: str,
        recursion_limit: int | None = None,
    ) -> AsyncIterator[AgentEvent]: ...

    async def cancel(self, thread_id: str) -> None: ...

    async def close(self) -> None: ...


class Clock(Protocol):
    """Nguồn thời gian; test dùng đồng hồ giả (T3)."""

    def monotonic(self) -> float: ...

    def now(self) -> datetime: ...
