"""Truy cập trực tiếp Ollama cho lệnh chat phụ trợ (auto-title, health check)."""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx

from ktoxz.config import get_settings
from ktoxz.logging_setup import get_logger

log = get_logger(__name__)


class ModelProviderError(Exception):
    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


class OllamaProvider:
    def __init__(self) -> None:
        s = get_settings()
        self.base_url = s.ollama_base_url.rstrip("/")
        self.chat_model = s.chat_model
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0))

    async def close(self) -> None:
        await self._client.aclose()

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_mode: bool = False,
        retries: int = 2,
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.chat_model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if json_mode:
            payload["format"] = "json"
        last_exc: Exception | None = None
        for attempt in range(retries):
            try:
                r = await self._client.post(f"{self.base_url}/api/chat", json=payload)
                if r.status_code == 404:
                    raise ModelProviderError(f"Không tìm thấy model: {self.chat_model}")
                if r.status_code >= 500:
                    raise ModelProviderError(f"ollama 5xx: {r.status_code}", transient=True)
                r.raise_for_status()
                content = (r.json().get("message") or {}).get("content", "")
                if not content:
                    raise ModelProviderError("Ollama trả phản hồi rỗng", transient=True)
                return content
            except ModelProviderError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_exc = e
            except Exception as e:  # noqa: BLE001
                raise ModelProviderError(f"chat thất bại: {e}") from e
            await asyncio.sleep(min(2**attempt * 0.5, 5.0) + random.uniform(0, 0.3))
        raise ModelProviderError(
            f"chat thất bại sau khi thử lại: {last_exc}", transient=True
        ) from last_exc

    async def check(self) -> bool:
        try:
            r = await self._client.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.chat_model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "stream": False,
                    "options": {"num_predict": 1},
                },
                timeout=30.0,
            )
            return r.status_code == 200
        except Exception as e:  # noqa: BLE001
            log.warning("ollama_check_failed", error=str(e)[:160])
            return False


_provider: OllamaProvider | None = None


def get_model_provider() -> OllamaProvider:
    global _provider
    if _provider is None:
        _provider = OllamaProvider()
    return _provider
