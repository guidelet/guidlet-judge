"""HarnessService: Octop HarnessAgent + Ollama, denylist mọi tool hệ thống.

Chỉ đăng ký 9 tool read-only của KtoxzJudge (build_tools). Phát hiện lặp:
cùng một tool + args gọi 3 lần → dừng stream thay vì cháy recursion_limit.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from ktoxz.config import get_settings
from ktoxz.logging_setup import get_logger
from ktoxz.services.agent_tools import RunScope, build_tools, current_scope

log = get_logger(__name__)


@dataclass
class HarnessEvent:
    type: str  # token | tool_started | tool_finished | usage | done
    data: dict = field(default_factory=dict)


class HarnessService:
    """Singleton cấp tiến trình, sở hữu HarnessAgent."""

    def __init__(self) -> None:
        self._agent = None
        self._lock = asyncio.Lock()
        self._build_attempted = False

    async def get_agent(self):
        if self._agent is None:
            async with self._lock:
                if self._agent is None:
                    if self._build_attempted:
                        raise RuntimeError("harness build trước đó thất bại — kiểm tra cấu hình Ollama")
                    self._build_attempted = True
                    self._agent = await asyncio.to_thread(self._build_agent)
        return self._agent

    def _build_agent(self):
        from octop_harness import HarnessAgent, HarnessAgentConfig, ModelConfig, ProviderConfig

        s = get_settings()
        provider = ProviderConfig(
            id="ollama",
            base_url=f"{s.ollama_base_url.rstrip('/')}/v1",
            api_key="ollama",
            protocol="openai",
            models=[
                ModelConfig(
                    id=s.chat_model,
                    name=s.chat_model,
                    max_input_tokens=128000,
                    context_window=131072,
                    max_output_tokens=8192,
                )
            ],
        )
        cfg = HarnessAgentConfig(
            name="ktoxzjudge",
            workspace_dir=str(s.harness_workspace),
            providers=[provider],
            default_model=f"ollama/{s.chat_model}",
            # Không shell, không filesystem host: workspace ảo của harness thôi;
            # denylist dưới là tầng phòng thủ thứ hai.
            backend={"type": "filesystem", "root_dir": str(s.harness_workspace)},
            web_search_tools=False,
            ask_user_enabled=False,
            team_enabled=False,
            memory_enabled=False,
            memory=None,
            media_generation=None,
            acp_delegate_enabled=False,
            pii_enabled=False,
            tool_guard_enabled=True,
            language="vi",
            todos_enabled=True,
            skills_dir=None,
            subagents_auto_load=False,
            tools_disabled=frozenset(
                {
                    # deepagents builtin fs/exec
                    "ls",
                    "read_file",
                    "write_file",
                    "edit_file",
                    "delete",
                    "glob",
                    "grep",
                    "execute",
                    # octop builtin net/shell/media/team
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
                }
            ),
        )
        agent = HarnessAgent(cfg)
        agent.append_mcp_tools(build_tools())
        log.info("harness_agent_built", model=s.chat_model)
        return agent

    def harness_thread_id(self, thread_id: str) -> str:
        return f"ktoxz-thread-{thread_id}"

    async def cancel(self, thread_id: str) -> None:
        try:
            agent = self._agent
            if agent is not None:
                agent.cancel(self.harness_thread_id(thread_id))
        except Exception as e:  # noqa: BLE001
            log.warning("harness_cancel_failed", error=str(e))

    async def close(self) -> None:
        try:
            if self._agent is not None:
                self._agent.close()
        except Exception:  # noqa: BLE001
            pass

    async def stream(
        self,
        *,
        scope: RunScope,
        system_prompt: str,
        history: list[dict],
        user_envelope: str,
        recursion_limit: int | None = None,
    ) -> "HarnessEvent":
        """Chạy một lượt agent; yield sự kiện đã chuẩn hóa.

        Loop detection: tool gọi lặp cùng tên+args 3 lần là agent kẹt — dừng
        stream; executor sẽ chốt bằng tokens đã thu được.
        """
        from octop_harness import ChatRequest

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
            async for chunk in agent.stream(req):
                ev = self._map_chunk(chunk, seen_tool_calls)
                if ev is None:
                    continue
                if ev.type == "tool_started":
                    sig = f"{ev.data.get('name', '')}:{ev.data.get('args', '')}"
                    n = call_counts.get(sig, 0) + 1
                    call_counts[sig] = n
                    if n >= 3:
                        log.warning(
                            "agent_loop_detected",
                            thread=scope.thread_id,
                            tool=ev.data.get("name"),
                            signature=sig[:200],
                        )
                        yield HarnessEvent(
                            "tool_finished",
                            {
                                "tool_call_id": ev.data.get("tool_call_id"),
                                "name": ev.data.get("name"),
                                "result": "Lặp lại cùng một thao tác 3 lần — dừng để tránh vòng lặp.",
                            },
                        )
                        break
                yield ev
            yield HarnessEvent("done", {})
        finally:
            current_scope.reset(token)

    def _map_chunk(self, chunk: dict, seen: set[str]) -> HarnessEvent | None:
        t = chunk.get("type")
        t = getattr(t, "value", t)  # enum → str
        if t == "token":
            return HarnessEvent("token", {"text": chunk.get("content", "")})
        if t == "tool_call_chunk":
            cid = chunk.get("id") or ""
            if cid and cid in seen:
                return None
            if cid:
                seen.add(cid)
            return HarnessEvent(
                "tool_started",
                {"tool_call_id": cid, "name": chunk.get("name", ""), "args": chunk.get("args", "")},
            )
        if t == "tool_result":
            msgs = chunk.get("messages") or []
            out = None
            for m in msgs:
                tcid = getattr(m, "tool_call_id", None) or ""
                name = getattr(m, "name", "") or ""
                content = str(getattr(m, "content", "") or "")
                out = HarnessEvent(
                    "tool_finished",
                    {"tool_call_id": tcid, "name": name, "result": content},
                )
            return out
        if t == "usage":
            u = chunk.get("usage") or {}
            return HarnessEvent(
                "usage",
                {"input_tokens": u.get("input_tokens", 0), "output_tokens": u.get("output_tokens", 0)},
            )
        return None


_service: HarnessService | None = None


def get_harness_service() -> HarnessService:
    global _service
    if _service is None:
        _service = HarnessService()
    return _service
