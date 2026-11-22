"""Smoke thật với vLLM OpenAI-compatible trên A6000 (không chạy trong CI mặc định, T4).

Chạy thủ công trong khung 12:00-05:50 với biến môi trường đã đặt:
    KTOXZ_LLM_BASE_URL=http://<host>:8001/v1
    KTOXZ_LLM_MODEL=google/gemma-4-31B-it
    KTOXZ_LLM_API_KEY=<đọc từ file quyền 600>
    uv run pytest -m integration tests/adapters/test_llm_smoke.py -v -s
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from langchain_core.tools import tool
from pydantic import SecretStr

from ktoxz.adapters.llm_registry import LlmSettings
from ktoxz.adapters.octop_harness import HarnessService, HarnessSettings
from ktoxz.adapters.openai_chat import OpenAIChatProvider
from ktoxz.domain.scope import RunScope
from ktoxz.errors import AgentRuntimeError, ModelProviderError


def _smoke_llm_settings() -> LlmSettings:
    base_url = os.environ.get("KTOXZ_LLM_BASE_URL", "").strip()
    model = os.environ.get("KTOXZ_LLM_MODEL", "").strip()
    api_key = os.environ.get("KTOXZ_LLM_API_KEY", "").strip()
    if not base_url or not model:
        pytest.skip("Cần đặt KTOXZ_LLM_BASE_URL và KTOXZ_LLM_MODEL để chạy smoke test LLM")
    return LlmSettings(
        provider="openai",
        base_url=base_url,
        model=model,
        api_key=SecretStr(api_key),
        context_window=16384,
        max_input_tokens=15360,
        max_output_tokens=256,
        timeout_seconds=60.0,
        connect_timeout_seconds=10.0,
        check_timeout_seconds=10.0,
        max_attempts=2,
    )


@pytest.mark.integration
async def test_smoke_vllm_chat_and_unavailable(tmp_path: Path) -> None:
    """Kiểm tra `check()`, hội thoại hỏi bài qua `OpenAIChatProvider`, `json_mode`, và lỗi cổng sai."""
    cfg = _smoke_llm_settings()
    chat = OpenAIChatProvider(
        cfg.base_url,
        cfg.model,
        api_key=cfg.api_key,
        timeout_seconds=cfg.timeout_seconds,
        connect_timeout_seconds=cfg.connect_timeout_seconds,
        check_timeout_seconds=cfg.check_timeout_seconds,
        max_attempts=cfg.max_attempts,
    )
    try:
        t0 = time.monotonic()
        ready = await chat.check()
        check_elapsed = time.monotonic() - t0
        assert ready is True, f"Model {cfg.model} không sẵn sàng trên endpoint đã cấu hình"

        t1 = time.monotonic()
        reply = await chat.chat(
            [
                {
                    "role": "system",
                    "content": (
                        "Bạn là trợ lý KtoxzJudge. Dữ liệu bài trong hệ thống: "
                        "[id=prb_tong_hai_so | Tổng hai số | 1000ms, 256MB | Cho a, b nguyên, in a + b]. "
                        "Trả lời ngắn gọn tối đa 2 câu bằng tiếng Việt."
                    ),
                },
                {
                    "role": "user",
                    "content": "Bài Tổng hai số có giới hạn thời gian bao nhiêu và yêu cầu in gì?",
                },
            ],
            temperature=0.0,
            max_tokens=128,
        )
        chat_elapsed = time.monotonic() - t1
        assert reply.strip()
        assert "1000" in reply
        assert chat.last_response_model == cfg.model

        t2 = time.monotonic()
        json_reply = await chat.chat(
            [
                {
                    "role": "system",
                    "content": 'Trả về đúng một JSON object có khóa "title" (tối đa 6 từ tiếng Việt).',
                },
                {"role": "user", "content": "Hỏi giới hạn thời gian bài Tổng hai số"},
            ],
            temperature=0.0,
            max_tokens=64,
            json_mode=True,
        )
        json_elapsed = time.monotonic() - t2
        parsed = json.loads(json_reply)
        assert isinstance(parsed, dict) and isinstance(parsed.get("title"), str)

        # Trỏ sai cổng (giả lập vLLM chưa lên) → báo lỗi rõ, không treo
        bad_url = os.environ.get("KTOXZ_LLM_UNAVAILABLE_URL", "http://127.0.0.1:19999/v1")
        bad_cfg = LlmSettings(
            provider="openai",
            base_url=bad_url,
            model=cfg.model,
            api_key=SecretStr(""),
            check_timeout_seconds=3.0,
            timeout_seconds=5.0,
            connect_timeout_seconds=3.0,
            max_attempts=1,
        )
        bad_chat = OpenAIChatProvider(
            bad_cfg.base_url,
            bad_cfg.model,
            timeout_seconds=bad_cfg.timeout_seconds,
            connect_timeout_seconds=bad_cfg.connect_timeout_seconds,
            check_timeout_seconds=bad_cfg.check_timeout_seconds,
            max_attempts=bad_cfg.max_attempts,
        )
        scope = RunScope(run_id="run_smoke", user_id="usr_smoke", thread_id="thd_smoke", is_admin=False)
        try:
            t3 = time.monotonic()
            assert await bad_chat.check() is False
            with pytest.raises(ModelProviderError) as chat_err:
                await bad_chat.chat([{"role": "user", "content": "hi"}], max_tokens=8)
            assert chat_err.value.transient is True

            bad_harness = HarnessService(
                HarnessSettings(llm=bad_cfg, workspace=tmp_path / "harness_bad"),
                [],
                readiness_check=bad_chat.check,
            )
            with pytest.raises(AgentRuntimeError, match="Model chưa sẵn sàng") as harness_err:
                async for _ in bad_harness.stream(
                    scope=scope,
                    system_prompt="sys",
                    history=[],
                    user_envelope="hi",
                ):
                    pass
            unavailable_elapsed = time.monotonic() - t3
        finally:
            await bad_chat.close()

        print(
            f"\nSMOKE VLLM OK: model_id={chat.last_response_model} "
            f"check={check_elapsed:.2f}s chat={chat_elapsed:.2f}s json_mode={json_elapsed:.2f}s "
            f"title={parsed.get('title')!r} reply_preview={reply.strip()[:160]!r}\n"
            f"SMOKE UNAVAILABLE OK ({unavailable_elapsed:.2f}s): "
            f"chat_err={str(chat_err.value)[:120]!r} harness_err={str(harness_err.value)!r}"
        )
    finally:
        await chat.close()


@pytest.mark.integration
async def test_smoke_vllm_harness_with_tools(tmp_path: Path) -> None:
    """Hội thoại đầy đủ qua `HarnessService` có tool read-only (cần vLLM bật `--enable-auto-tool-choice`)."""
    cfg = _smoke_llm_settings()
    chat = OpenAIChatProvider(
        cfg.base_url,
        cfg.model,
        api_key=cfg.api_key,
        timeout_seconds=cfg.timeout_seconds,
        connect_timeout_seconds=cfg.connect_timeout_seconds,
        check_timeout_seconds=cfg.check_timeout_seconds,
        max_attempts=cfg.max_attempts,
    )

    @tool
    async def list_problems() -> str:
        """Liệt kê danh sách bài toán đang có trong hệ thống KtoxzJudge."""
        return "- id=prb_tong_hai_so | slug=tong-hai-so | Tiêu đề: Tổng hai số (1000ms, 256MB)"

    @tool
    async def get_problem(problem_id: str) -> str:
        """Đọc đề bài toán theo problem_id (không lộ input ẩn)."""
        if problem_id in ("prb_tong_hai_so", "tong-hai-so"):
            return (
                "Tiêu đề: Tổng hai số\n"
                "Giới hạn: 1000ms, 256MB\n"
                "Đề bài: Cho hai số nguyên a và b (-10^9 <= a, b <= 10^9). Hãy in ra tổng a + b."
            )
        return "Không tìm thấy bài toán."

    harness = HarnessService(
        HarnessSettings(llm=cfg, workspace=tmp_path / "harness"),
        [list_problems, get_problem],
        readiness_check=chat.check,
    )
    scope = RunScope(
        run_id="run_smoke_tools", user_id="usr_smoke", thread_id="thd_smoke_tools", is_admin=False
    )
    tokens: list[str] = []
    tools_used: list[str] = []
    t0 = time.monotonic()
    try:
        async for ev in harness.stream(
            scope=scope,
            system_prompt=(
                "Bạn là trợ lý KtoxzJudge. Dùng công cụ để tra cứu bài toán và trả lời ngắn gọn (<= 3 câu) "
                "bằng tiếng Việt."
            ),
            history=[],
            user_envelope="Hệ thống đang có bài Tổng hai số không? Cho biết giới hạn thời gian và yêu cầu chính.",
            recursion_limit=10,
        ):
            if ev.type == "token":
                tokens.append(str(ev.data.get("text", "")))
            elif ev.type == "tool_started":
                tools_used.append(str(ev.data.get("name", "")))
    finally:
        await harness.close()
        await chat.close()

    elapsed = time.monotonic() - t0
    reply = "".join(tokens).strip()
    assert reply, "Trợ lý không trả nội dung"
    print(
        f"\nSMOKE HARNESS OK: model_id={cfg.model} elapsed={elapsed:.2f}s "
        f"tools={tools_used} reply_preview={reply[:160]!r}"
    )
