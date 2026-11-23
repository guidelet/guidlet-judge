"""Adapter Octop HarnessAgent kết hợp LLM qua registry, chặn mọi tool hệ thống.

Chỉ đăng ký tool read-only của KtoxzJudge. Phát hiện lặp: cùng một tool + args
gọi 3 lần thì dừng stream thay vì cháy recursion_limit.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from deepagents.middleware.summarization import (
    SUMMARIZATION_EVENT_KEY,
    SummarizationMiddleware,
    compute_summarization_defaults,
)
from langchain.agents.middleware.types import ExtendedModelResponse, ModelRequest, ModelResponse
from langchain_core.tools import BaseTool
from octop_harness import ChatRequest, HarnessAgent, HarnessAgentConfig
from octop_harness.backends import resolve_backend
from octop_harness.llm import build_chat_model as build_harness_chat_model

from ktoxz.adapters.llm_registry import LlmSettings, build_harness_provider_config
from ktoxz.adapters.thought_filter import GemmaThoughtFilter
from ktoxz.domain.scope import RunScope
from ktoxz.errors import AgentRuntimeError
from ktoxz.logging_setup import get_logger
from ktoxz.ports import AgentEvent
from ktoxz.services.agent_tools import current_scope

log = get_logger(__name__)

LOOP_REPEAT_LIMIT = 3
ReadinessCheck = Callable[[], Awaitable[bool]]

_LLM_UNAVAILABLE_ERROR_NAMES: frozenset[str] = frozenset(
    {
        "APIConnectionError",
        "APITimeoutError",
        "OpenAIConnectionError",
        "InternalServerError",
        "ServiceUnavailableError",
    }
)


def _is_llm_unavailable_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.HTTPError, OSError)):
        return True
    if type(exc).__name__ in _LLM_UNAVAILABLE_ERROR_NAMES:
        return True
    status_code = getattr(exc, "status_code", None)
    return isinstance(status_code, int) and status_code >= 500


# Tool có sẵn của deepagents/octop đụng filesystem, shell, mạng, media, team: tắt hết.
DISABLED_BUILTIN_TOOLS = frozenset(
    {
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "delete",
        "glob",
        "grep",
        "execute",
        "browser_use",
        "web_fetch",
        "web_search",
        "execute_shell",
        "shell",
        "send_file_to_user",
        "generate_image",
        "generate_video",
        "task",
        "ask_agent",
        "agent_list",
        "write_todos",
        "current_time",
        "desktop_screenshot",
        "read_env_file",
        "write_env_file",
    }
)


def _tool_name(tool: BaseTool | dict[str, Any]) -> str:
    if isinstance(tool, dict):
        fn = tool.get("function")
        if isinstance(fn, dict):
            fn_name = fn.get("name")
            if isinstance(fn_name, str):
                return fn_name
        name = tool.get("name")
        return name if isinstance(name, str) else ""
    attr = getattr(tool, "name", None)
    return attr if isinstance(attr, str) else ""


class _ToolFilteringSummarizationMiddleware(SummarizationMiddleware):
    """Giữ nguyên `SummarizationMiddleware` của deepagents, nhưng lọc bỏ tool bị tắt trước
    khi đếm token và kiểm tra ngân sách input (A3).

    Ngưỡng tóm tắt (`trigger=0.85`, `keep=0.10`, `truncate_args_settings`) được tính tự động
    từ `model.profile['max_input_tokens']` (đọc từ `KTOXZ_LLM_MAX_INPUT_TOKENS`).
    """

    # Giữ đúng tên slot để deepagents._apply_custom_middleware thay thế in-place thay vì chồng 2 lớp.
    name = "SummarizationMiddleware"

    def __init__(self, *args: Any, disabled_tools: frozenset[str], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._disabled_tools = disabled_tools

    def _filter_tools(self, request: ModelRequest) -> ModelRequest:
        tools_in: list[BaseTool | dict[str, Any]] = list(request.tools or [])
        filtered = [t for t in tools_in if _tool_name(t) not in self._disabled_tools]
        if len(filtered) == len(tools_in):
            return request
        return request.override(tools=filtered)

    @staticmethod
    def _log_if_summarized(result: ModelResponse | ExtendedModelResponse) -> None:
        if isinstance(result, ExtendedModelResponse):
            update = getattr(result.command, "update", None)
            if isinstance(update, Mapping) and SUMMARIZATION_EVENT_KEY in update:
                event = update[SUMMARIZATION_EVENT_KEY]
                cutoff = event.get("cutoff_index") if isinstance(event, Mapping) else None
                log.info("harness_summarization_triggered", cutoff_index=cutoff)

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse | ExtendedModelResponse:
        result = super().wrap_model_call(self._filter_tools(request), handler)
        self._log_if_summarized(result)
        return result

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelResponse | ExtendedModelResponse:
        result = await super().awrap_model_call(self._filter_tools(request), handler)
        self._log_if_summarized(result)
        return result


@dataclass(frozen=True)
class HarnessSettings:
    llm: LlmSettings
    workspace: Path


class HarnessService:
    """Cài port `AgentRuntime`; dựng HarnessAgent lười ở lần chạy đầu.

    Args:
        settings: Cấu hình LLM (dùng qua registry) và workspace ảo của harness.
        tools: Tool LangChain đã gắn phụ thuộc (xem `agent_tools.build_tools`).
        readiness_check: Hàm kiểm trạng thái sẵn sàng của LLM trước khi stream (tùy chọn).
    """

    def __init__(
        self,
        settings: HarnessSettings,
        tools: Sequence[BaseTool],
        *,
        readiness_check: ReadinessCheck | None = None,
    ) -> None:
        self._settings = settings
        self._tools = list(tools)
        self._readiness_check = readiness_check
        self._agent: HarnessAgent | None = None
        self._lock = asyncio.Lock()
        self._build_attempted = False

    async def get_agent(self) -> HarnessAgent:
        """Trả agent đã dựng; build lỗi một lần thì không thử lại (tránh treo mỗi lượt).

        Raises:
            AgentRuntimeError: lần build trước đã thất bại.
        """
        if self._agent is None:
            async with self._lock:
                if self._agent is None:
                    if self._build_attempted:
                        raise AgentRuntimeError(
                            "Không dựng được agent runtime trước đó — kiểm tra cấu hình LLM"
                        )
                    self._build_attempted = True
                    self._agent = await asyncio.to_thread(self._build_agent)
        return self._agent

    def _build_agent(self) -> HarnessAgent:
        s = self._settings
        provider = build_harness_provider_config(s.llm)
        cfg = HarnessAgentConfig(
            name="ktoxzjudge",
            workspace_dir=str(s.workspace),
            providers=[provider],
            default_model=f"{provider.id}/{s.llm.model}",
            # Không shell, không filesystem host: workspace ảo của harness thôi;
            # tools_disabled là tầng phòng thủ thứ hai.
            backend={"type": "filesystem", "root_dir": str(s.workspace)},
            web_search_tools=False,
            ask_user_enabled=False,
            team_enabled=False,
            memory_enabled=False,
            memory=None,
            media_generation=None,
            acp_delegate_enabled=False,
            pii_enabled=False,
            tool_guard_enabled=True,
            # octop-harness 1.0.5 chỉ chấp nhận 'en' hoặc 'zh' (trả lời tiếng Việt điều khiển qua SYSTEM_PROMPT).
            language="en",
            todos_enabled=False,
            skills_dir=None,
            subagents_auto_load=False,
            tools_disabled=DISABLED_BUILTIN_TOOLS,
        )
        summary_model = build_harness_chat_model(provider, provider.models[0])
        summary_backend = resolve_backend(
            {"type": "filesystem", "root_dir": str(s.workspace)},
            workspace_dir=s.workspace,
        )
        summary_defaults = compute_summarization_defaults(summary_model)
        cfg.middleware = [
            _ToolFilteringSummarizationMiddleware(
                model=summary_model,
                backend=summary_backend,
                trigger=summary_defaults["trigger"],
                keep=summary_defaults["keep"],
                truncate_args_settings=summary_defaults["truncate_args_settings"],
                trim_tokens_to_summarize=max(512, s.llm.max_input_tokens // 2),
                disabled_tools=DISABLED_BUILTIN_TOOLS,
            )
        ]
        agent = HarnessAgent(cfg)
        agent.append_mcp_tools(self._tools)
        log.info("harness_agent_built", provider=provider.id, model=s.llm.model)
        return agent

    @staticmethod
    def harness_thread_id(thread_id: str) -> str:
        return f"ktoxz-thread-{thread_id}"

    async def cancel(self, thread_id: str) -> None:
        if self._agent is not None:
            self._agent.cancel(self.harness_thread_id(thread_id))

    async def close(self) -> None:
        if self._agent is not None:
            self._agent.close()

    async def stream(
        self,
        *,
        scope: RunScope,
        system_prompt: str,
        history: list[dict[str, str]],
        user_envelope: str,
        recursion_limit: int | None = None,
    ) -> AsyncIterator[AgentEvent]:
        """Chạy một lượt agent; yield sự kiện đã chuẩn hóa, kết thúc bằng `done`.

        Raises:
            AgentRuntimeError: model chưa sẵn sàng hoặc lỗi kết nối tới dịch vụ LLM.
        """
        if self._readiness_check is not None and not await self._readiness_check():
            raise AgentRuntimeError(
                f"Model chưa sẵn sàng ({self._settings.llm.model}) — vui lòng thử lại sau ít phút."
            )
        agent = await self.get_agent()
        token = current_scope.set(scope)
        try:
            req = ChatRequest(
                messages=(
                    [{"role": "system", "content": system_prompt}]
                    + history
                    + [{"role": "user", "content": user_envelope}]
                ),
                thread_id=self.harness_thread_id(scope.thread_id),
                user=scope.user_id,
                source="ktoxzjudge-web",
                recursion_limit=recursion_limit,
            )
            seen_tool_calls: set[str] = set()
            call_counts: dict[str, int] = {}
            thought_filter = GemmaThoughtFilter()
            emitted_visible_text = False
            try:
                async for chunk in agent.stream(req):
                    ev = map_chunk(chunk, seen_tool_calls)
                    if ev is None:
                        continue
                    if ev.type == "token":
                        visible = thought_filter.feed(str(ev.data.get("text") or ""))
                        if not visible:
                            continue
                        if visible.strip():
                            emitted_visible_text = True
                        yield AgentEvent("token", {"text": visible})
                        continue
                    if ev.type == "tool_started":
                        sig = f"{ev.data.get('name', '')}:{ev.data.get('args', '')}"
                        call_counts[sig] = call_counts.get(sig, 0) + 1
                        if call_counts[sig] >= LOOP_REPEAT_LIMIT:
                            log.warning(
                                "agent_loop_detected",
                                thread=scope.thread_id,
                                tool=ev.data.get("name"),
                                signature=sig[:200],
                            )
                            yield AgentEvent(
                                "tool_finished",
                                {
                                    "tool_call_id": ev.data.get("tool_call_id"),
                                    "name": ev.data.get("name"),
                                    "result": "Lặp lại cùng một thao tác 3 lần — dừng để tránh vòng lặp.",
                                },
                            )
                            break
                    yield ev
            except Exception as exc:  # noqa: BLE001 - đổi lỗi kết nối/5xx của SDK LLM thành lỗi domain rõ ràng (E2)
                if _is_llm_unavailable_error(exc):
                    log.warning(
                        "harness_llm_unavailable",
                        provider=self._settings.llm.provider,
                        model=self._settings.llm.model,
                        error=str(exc)[:200],
                    )
                    raise AgentRuntimeError(
                        f"Model chưa sẵn sàng ({self._settings.llm.model}) — không kết nối được dịch vụ LLM."
                    ) from exc
                raise
            tail = thought_filter.finish()
            if tail:
                if tail.strip():
                    emitted_visible_text = True
                yield AgentEvent("token", {"text": tail})
            if thought_filter.saw_thought and not emitted_visible_text:
                raise AgentRuntimeError("Model chỉ trả kênh suy nghĩ, không có nội dung trả lời.")
            yield AgentEvent("done", {})
        finally:
            current_scope.reset(token)


# Any: octop_harness không công bố kiểu cho chunk stream; chỉ đọc qua .get() có mặc định.
def map_chunk(chunk: Mapping[str, Any], seen: set[str]) -> AgentEvent | None:
    """Đổi chunk của octop sang `AgentEvent`; bỏ chunk tool_call trùng id."""
    t = chunk.get("type")
    t = getattr(t, "value", t)  # enum → str
    if t == "token":
        return AgentEvent("token", {"text": chunk.get("content", "")})
    if t == "tool_call_chunk":
        cid = chunk.get("id") or ""
        name = chunk.get("name") or ""
        # vLLM/OpenAI stream tách các mảnh args tiếp theo với id=None, name=None; chỉ phát tool_started khi có tên tool.
        if not name or (cid and cid in seen):
            return None
        if cid:
            seen.add(cid)
        return AgentEvent(
            "tool_started",
            {"tool_call_id": cid, "name": name, "args": chunk.get("args") or ""},
        )
    if t == "tool_result":
        out = None
        for m in chunk.get("messages") or []:
            out = AgentEvent(
                "tool_finished",
                {
                    "tool_call_id": getattr(m, "tool_call_id", None) or "",
                    "name": getattr(m, "name", "") or "",
                    "result": str(getattr(m, "content", "") or ""),
                },
            )
        return out
    if t == "usage":
        u = chunk.get("usage") or {}
        return AgentEvent(
            "usage",
            {"input_tokens": u.get("input_tokens", 0), "output_tokens": u.get("output_tokens", 0)},
        )
    return None
