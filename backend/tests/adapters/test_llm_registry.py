"""Strategy + Registry LLM, kiểm tra config Pydantic và HarnessService (không gọi mạng, T3)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain_core.tools import tool
from pydantic import SecretStr, ValidationError

from ktoxz.adapters.llm_registry import (
    LlmSettings,
    build_chat_model,
    build_harness_provider_config,
    get_llm_provider,
)
from ktoxz.adapters.octop_harness import (
    DISABLED_BUILTIN_TOOLS,
    HarnessService,
    HarnessSettings,
    _ToolFilteringSummarizationMiddleware,
    map_chunk,
)
from ktoxz.adapters.ollama import OllamaProvider
from ktoxz.adapters.openai_chat import OpenAIChatProvider
from ktoxz.config import Settings
from ktoxz.domain.scope import RunScope
from ktoxz.errors import AgentRuntimeError
from ktoxz.routers.misc import ready as ready_endpoint


def _base_settings_kwargs(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "api_host": "127.0.0.1",
        "web_origin": "http://test",
        "admin_password": "password123",
        "database_url": "postgresql+asyncpg://u:p@localhost:5433/db",
        "testgen_api_url": "http://testgen.invalid",
    }
    data.update(overrides)
    return data


def test_settings_default_context_window_and_legacy_ollama_compatibility() -> None:
    settings = Settings(
        **_base_settings_kwargs(
            ollama_base_url="http://127.0.0.1:11434",
            chat_model="qwen2.5:7b",
        )
    )
    assert settings.llm_provider == "ollama"
    assert settings.llm_base_url == "http://127.0.0.1:11434"
    assert settings.llm_model == "qwen2.5:7b"
    assert settings.llm_api_key.get_secret_value() == ""
    assert settings.llm_context_window <= 16384
    assert settings.llm_max_input_tokens + settings.llm_max_output_tokens <= settings.llm_context_window


def test_settings_openai_does_not_require_legacy_ollama_vars() -> None:
    settings = Settings(
        **_base_settings_kwargs(
            llm_provider="openai",
            llm_base_url="http://127.0.0.1:8001/v1",
            llm_model="google/gemma-4-31B-it",
            llm_api_key=SecretStr("top-secret-key"),
        )
    )
    assert settings.llm_provider == "openai"
    assert settings.llm_base_url == "http://127.0.0.1:8001/v1"
    assert settings.llm_model == "google/gemma-4-31B-it"
    assert "top-secret-key" not in repr(settings)
    assert settings.llm_api_key.get_secret_value() == "top-secret-key"


def test_settings_rejects_token_budget_exceeding_context_window() -> None:
    with pytest.raises(ValidationError, match="KTOXZ_LLM_CONTEXT_WINDOW"):
        Settings(
            **_base_settings_kwargs(
                llm_provider="openai",
                llm_base_url="http://127.0.0.1:8001/v1",
                llm_model="google/gemma-4-31B-it",
                llm_context_window=8192,
                llm_max_input_tokens=6000,
                llm_max_output_tokens=3000,
            )
        )


def test_settings_rejects_unknown_llm_provider_at_startup() -> None:
    with pytest.raises(ValidationError):
        Settings(
            **_base_settings_kwargs(
                llm_provider="anthropic-unknown",
                llm_base_url="http://example.invalid",
                llm_model="m",
            )
        )


def test_settings_rejects_missing_openai_base_url_or_model() -> None:
    with pytest.raises(ValidationError, match="KTOXZ_LLM_BASE_URL"):
        Settings(**_base_settings_kwargs(llm_provider="openai", llm_model="google/gemma-4-31B-it"))
    with pytest.raises(ValidationError, match="KTOXZ_LLM_MODEL"):
        Settings(**_base_settings_kwargs(llm_provider="openai", llm_base_url="http://127.0.0.1:8001/v1"))


async def test_registry_builds_ollama_chat_model_and_provider_config() -> None:
    cfg = LlmSettings(
        provider="ollama",
        base_url="http://127.0.0.1:11434",
        model="qwen2.5:7b",
        context_window=16384,
        max_input_tokens=12288,
        max_output_tokens=4096,
    )
    chat = build_chat_model(cfg)
    try:
        assert isinstance(chat, OllamaProvider)
        assert chat.base_url == "http://127.0.0.1:11434"
        assert chat.chat_model == "qwen2.5:7b"
    finally:
        await chat.close()

    provider_cfg = build_harness_provider_config(cfg)
    assert provider_cfg.id == "ollama"
    assert provider_cfg.base_url == "http://127.0.0.1:11434/v1"
    assert provider_cfg.api_key == "ollama"
    assert provider_cfg.models[0].id == "qwen2.5:7b"
    assert provider_cfg.models[0].context_window == 16384
    assert provider_cfg.models[0].max_input_tokens == 12288
    assert provider_cfg.models[0].max_output_tokens == 4096


async def test_registry_builds_openai_chat_model_and_provider_config() -> None:
    cfg = LlmSettings(
        provider="openai",
        base_url="http://127.0.0.1:8001/v1/",
        model="google/gemma-4-31B-it",
        api_key=SecretStr("vllm-key"),
        context_window=16384,
        max_input_tokens=12000,
        max_output_tokens=4000,
    )
    chat = build_chat_model(cfg)
    try:
        assert isinstance(chat, OpenAIChatProvider)
        assert chat.base_url == "http://127.0.0.1:8001/v1"
        assert chat.model == "google/gemma-4-31B-it"
    finally:
        await chat.close()

    provider_cfg = build_harness_provider_config(cfg)
    assert provider_cfg.id == "openai"
    assert provider_cfg.base_url == "http://127.0.0.1:8001/v1"
    assert provider_cfg.api_key == "vllm-key"
    assert provider_cfg.models[0].id == "google/gemma-4-31B-it"
    assert provider_cfg.models[0].context_window == 16384
    assert provider_cfg.models[0].max_input_tokens == 12000
    assert provider_cfg.models[0].max_output_tokens == 4000


def test_registry_rejects_unknown_provider() -> None:
    with pytest.raises(ValueError, match="không được hỗ trợ"):
        get_llm_provider("unknown-provider")


async def test_harness_fails_fast_with_clear_message_when_model_not_ready(tmp_path: Path) -> None:
    async def not_ready() -> bool:
        return False

    cfg = LlmSettings(
        provider="openai",
        base_url="http://127.0.0.1:19999/v1",
        model="google/gemma-4-31B-it",
    )
    service = HarnessService(HarnessSettings(llm=cfg, workspace=tmp_path), [], readiness_check=not_ready)
    scope = RunScope(run_id="run_1", user_id="usr_1", thread_id="thd_1", is_admin=False)

    with pytest.raises(AgentRuntimeError, match="Model chưa sẵn sàng"):
        async for _ in service.stream(
            scope=scope,
            system_prompt="sys",
            history=[],
            user_envelope="hi",
        ):
            pass


async def test_harness_builds_agent_from_registry_without_hardcoded_ollama(tmp_path: Path) -> None:
    cfg = LlmSettings(
        provider="openai",
        base_url="http://127.0.0.1:8001/v1",
        model="google/gemma-4-31B-it",
        api_key=SecretStr("vllm-key"),
        context_window=16384,
        max_input_tokens=12288,
        max_output_tokens=4096,
    )
    service = HarnessService(HarnessSettings(llm=cfg, workspace=tmp_path), [])
    agent = await service.get_agent()
    try:
        assert agent.config.default_model == "openai/google/gemma-4-31B-it"
        assert len(agent.config.providers) == 1
        assert agent.config.providers[0].id == "openai"
        assert agent.config.providers[0].base_url == "http://127.0.0.1:8001/v1"
        assert agent.config.providers[0].models[0].context_window == 16384
        assert {
            "read_env_file",
            "write_env_file",
            "desktop_screenshot",
            "write_todos",
        } <= DISABLED_BUILTIN_TOOLS
    finally:
        await service.close()


async def test_harness_build_failure_error_is_provider_agnostic(tmp_path: Path) -> None:
    cfg = LlmSettings(
        provider="unknown-provider",
        base_url="http://127.0.0.1:8001/v1",
        model="google/gemma-4-31B-it",
    )
    service = HarnessService(HarnessSettings(llm=cfg, workspace=tmp_path), [])
    with pytest.raises(ValueError, match="không được hỗ trợ"):
        await service.get_agent()
    with pytest.raises(AgentRuntimeError) as exc_info:
        await service.get_agent()
    assert "ollama" not in str(exc_info.value).lower()


def test_map_chunk_ignores_streamed_tool_arg_deltas_without_name() -> None:
    seen: set[str] = set()
    first = map_chunk({"type": "tool_call_chunk", "id": "call_1", "name": "get_problem", "args": ""}, seen)
    delta = map_chunk({"type": "tool_call_chunk", "id": None, "name": None, "args": '{"id":"p1"}'}, seen)
    dup = map_chunk({"type": "tool_call_chunk", "id": "call_1", "name": "get_problem", "args": "{}"}, seen)
    assert first is not None and first.type == "tool_started" and first.data["name"] == "get_problem"
    assert delta is None
    assert dup is None


async def test_harness_keeps_summarization_middleware_and_filters_disabled_tools(tmp_path: Path) -> None:
    @tool
    async def list_problems() -> str:
        """Liệt kê bài toán."""
        return "ok"

    cfg = LlmSettings(
        provider="openai",
        base_url="http://127.0.0.1:8001/v1",
        model="google/gemma-4-31B-it",
        api_key=SecretStr("vllm-key"),
        context_window=8192,
        max_input_tokens=6144,
        max_output_tokens=2048,
    )
    service = HarnessService(HarnessSettings(llm=cfg, workspace=tmp_path), [list_problems])
    agent = await service.get_agent()
    try:
        middlewares = list(agent.config.middleware or [])
        summarizers = [m for m in middlewares if isinstance(m, SummarizationMiddleware)]
        assert len(summarizers) == 1
        mw = summarizers[0]
        assert isinstance(mw, _ToolFilteringSummarizationMiddleware)
        assert mw.name == "SummarizationMiddleware"
        # Ngưỡng đọc từ profile max_input_tokens (fraction-based), không số cứng.
        assert mw._lc_helper.trigger == ("fraction", 0.85)
        assert mw._lc_helper.keep == ("fraction", 0.10)
        assert mw._lc_helper.trim_tokens_to_summarize == 3072
        assert mw._truncate_args_trigger == ("fraction", 0.85)
        assert mw._truncate_args_keep == ("fraction", 0.10)
        assert isinstance(mw._lc_helper.model.profile, dict)
        assert mw._lc_helper.model.profile["max_input_tokens"] == 6144
        assert mw._lc_helper.model.profile["context_window"] == 8192

        # Lọc bỏ toàn bộ DISABLED_BUILTIN_TOOLS, giữ lại tool read-only của KtoxzJudge.
        fake_tools = [{"type": "function", "function": {"name": n}} for n in sorted(DISABLED_BUILTIN_TOOLS)]
        fake_tools.append(list_problems)
        captured: dict[str, Any] = {}

        class FakeReq:
            tools = fake_tools

            def override(self, **kwargs: Any) -> Any:
                captured.update(kwargs)
                return self

        mw._filter_tools(FakeReq())  # type: ignore[arg-type] - kiểm tra trực tiếp hàm lọc tool (T3)
        remaining = captured["tools"]
        assert remaining == [list_problems]
    finally:
        await service.close()


async def test_ready_endpoint_exposes_llm_without_legacy_ollama_key() -> None:
    class FakeConn:
        async def __aenter__(self) -> FakeConn:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def execute(self, _: object) -> None:
            return None

    class FakeEngine:
        def connect(self) -> FakeConn:
            return FakeConn()

    class FakeChat:
        async def check(self) -> bool:
            return True

    class FakeJudge:
        async def languages(self) -> list[dict[str, str]]:
            return [{"id": "cpp20", "name": "C++20"}]

    fake_container = SimpleNamespace(
        database=SimpleNamespace(engine=FakeEngine()),
        chat_model=FakeChat(),
        judge=FakeJudge(),
        settings=SimpleNamespace(llm_provider="openai", llm_model="google/gemma-4-31B-it"),
    )
    payload = await ready_endpoint(fake_container)  # type: ignore[arg-type] - container giả cho unit test (T3)
    checks = payload["checks"]
    assert isinstance(checks, dict)
    assert "ollama" not in checks
    assert checks["llm"] == {"ready": True, "provider": "openai", "model": "google/gemma-4-31B-it"}
    assert checks["database"] is True
    assert checks["testgen"] is True
