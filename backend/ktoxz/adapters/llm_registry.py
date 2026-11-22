"""Strategy + Registry ánh xạ `llm_provider` sang `ChatModel` và `ProviderConfig` (A4).

Thêm provider mới là đăng ký thêm một `LlmProviderFactory` vào `LLM_PROVIDERS`,
không sửa `if/elif` ở `container.py` hay `octop_harness.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from octop_harness import ModelConfig, ProviderConfig
from pydantic import SecretStr

from ktoxz.adapters.ollama import OllamaProvider
from ktoxz.adapters.openai_chat import OpenAIChatProvider
from ktoxz.ports import ChatModel

if TYPE_CHECKING:
    from ktoxz.config import Settings

ChatModelBuilder = Callable[["LlmSettings"], ChatModel]
HarnessProviderBuilder = Callable[["LlmSettings"], ProviderConfig]


@dataclass(frozen=True)
class LlmSettings:
    """Tham số LLM chuẩn hóa tiêm vào registry, `ChatModel` và harness (A7)."""

    provider: str
    base_url: str
    model: str
    api_key: SecretStr = SecretStr("")
    context_window: int = 16384
    max_input_tokens: int = 12288
    max_output_tokens: int = 4096
    timeout_seconds: float = 120.0
    connect_timeout_seconds: float = 10.0
    check_timeout_seconds: float = 10.0
    max_attempts: int = 2

    @classmethod
    def from_settings(cls, settings: Settings) -> LlmSettings:
        """Tạo cấu hình LLM từ `Settings` đã được Pydantic kiểm tra."""
        return cls(
            provider=settings.llm_provider,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            context_window=settings.llm_context_window,
            max_input_tokens=settings.llm_max_input_tokens,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout_seconds=settings.llm_timeout_seconds,
            connect_timeout_seconds=settings.llm_connect_timeout_seconds,
            check_timeout_seconds=settings.llm_check_timeout_seconds,
            max_attempts=settings.llm_max_attempts,
        )


@dataclass(frozen=True)
class LlmProviderFactory:
    """Cặp hàm dựng cho một provider LLM: `ChatModel` phụ trợ và `ProviderConfig` của harness."""

    build_chat_model: ChatModelBuilder
    build_provider_config: HarnessProviderBuilder


def _model_config(cfg: LlmSettings) -> ModelConfig:
    return ModelConfig(
        id=cfg.model,
        name=cfg.model,
        max_input_tokens=cfg.max_input_tokens,
        context_window=cfg.context_window,
        max_output_tokens=cfg.max_output_tokens,
    )


def _build_ollama_chat_model(cfg: LlmSettings) -> ChatModel:
    return OllamaProvider(
        cfg.base_url,
        cfg.model,
        retries=cfg.max_attempts,
        timeout_seconds=cfg.timeout_seconds,
        connect_timeout_seconds=cfg.connect_timeout_seconds,
        check_timeout_seconds=cfg.check_timeout_seconds,
    )


def _build_ollama_provider_config(cfg: LlmSettings) -> ProviderConfig:
    base = cfg.base_url.rstrip("/")
    openai_base = base if base.endswith("/v1") else f"{base}/v1"
    # ProviderConfig của octop_harness yêu cầu api_key khác rỗng ngay cả với Ollama local.
    api_key = cfg.api_key.get_secret_value().strip() or "ollama"
    return ProviderConfig(
        id="ollama",
        base_url=openai_base,
        api_key=api_key,
        protocol="openai",
        models=[_model_config(cfg)],
    )


def _build_openai_chat_model(cfg: LlmSettings) -> ChatModel:
    return OpenAIChatProvider(
        cfg.base_url,
        cfg.model,
        api_key=cfg.api_key,
        timeout_seconds=cfg.timeout_seconds,
        connect_timeout_seconds=cfg.connect_timeout_seconds,
        check_timeout_seconds=cfg.check_timeout_seconds,
        max_attempts=cfg.max_attempts,
    )


def _build_openai_provider_config(cfg: LlmSettings) -> ProviderConfig:
    # ProviderConfig của octop_harness yêu cầu api_key khác rỗng; vLLM không bật auth chấp nhận placeholder.
    api_key = cfg.api_key.get_secret_value().strip() or "EMPTY"
    return ProviderConfig(
        id="openai",
        base_url=cfg.base_url.rstrip("/"),
        api_key=api_key,
        protocol="openai",
        models=[_model_config(cfg)],
    )


LLM_PROVIDERS: MappingProxyType[str, LlmProviderFactory] = MappingProxyType(
    {
        "ollama": LlmProviderFactory(
            build_chat_model=_build_ollama_chat_model,
            build_provider_config=_build_ollama_provider_config,
        ),
        "openai": LlmProviderFactory(
            build_chat_model=_build_openai_chat_model,
            build_provider_config=_build_openai_provider_config,
        ),
    }
)


def get_llm_provider(provider: str) -> LlmProviderFactory:
    """Tra cứu cặp hàm dựng theo tên `llm_provider`.

    Raises:
        ValueError: tên provider chưa đăng ký.
    """
    factory = LLM_PROVIDERS.get(provider)
    if factory is None:
        supported = ", ".join(sorted(LLM_PROVIDERS))
        raise ValueError(f"LLM provider không được hỗ trợ: {provider!r} (hợp lệ: {supported})")
    return factory


def build_chat_model(cfg: LlmSettings) -> ChatModel:
    """Dựng adapter `ChatModel` theo registry (A4)."""
    return get_llm_provider(cfg.provider).build_chat_model(cfg)


def build_harness_provider_config(cfg: LlmSettings) -> ProviderConfig:
    """Dựng `ProviderConfig` cho `octop_harness` theo registry (A4)."""
    return get_llm_provider(cfg.provider).build_provider_config(cfg)
