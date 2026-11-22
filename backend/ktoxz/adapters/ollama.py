"""Adapter Ollama cho lệnh chat phụ trợ (đặt tiêu đề, health check)."""

from __future__ import annotations

import asyncio
import random

import httpx

from ktoxz.errors import ModelProviderError
from ktoxz.logging_setup import get_logger
from ktoxz.ports import JsonDict

log = get_logger(__name__)


class OllamaProvider:
    """Cài port `ChatModel` qua `/api/chat` của Ollama.

    Args:
        base_url: Gốc Ollama.
        chat_model: Tên model; model không có thì báo lỗi, không đổi sang model khác (E3).
        retries: Số lần thử tối đa cho lỗi tạm thời (E4).
        client: httpx client (test truyền client giả).
    """

    def __init__(
        self,
        base_url: str,
        chat_model: str,
        *,
        retries: int = 2,
        timeout_seconds: float = 120.0,
        connect_timeout_seconds: float = 10.0,
        check_timeout_seconds: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.chat_model = chat_model
        self.retries = retries
        self._check_timeout = check_timeout_seconds
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=connect_timeout_seconds)
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str:
        """Gửi một lượt chat, trả nội dung text.

        Raises:
            ModelProviderError: model không tồn tại, phản hồi rỗng/hỏng, hoặc hết lượt thử.
        """
        payload: JsonDict = {
            "model": self.chat_model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if json_mode:
            payload["format"] = "json"
        last_exc: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = await self._client.post(f"{self.base_url}/api/chat", json=payload)
                if r.status_code == 404:
                    raise ModelProviderError(f"Không tìm thấy model: {self.chat_model}")
                if r.status_code >= 500:
                    raise ModelProviderError(f"ollama 5xx: {r.status_code}", transient=True)
                r.raise_for_status()
                content = (r.json().get("message") or {}).get("content", "")
                if not isinstance(content, str) or not content:
                    raise ModelProviderError("Ollama trả phản hồi rỗng", transient=True)
                return content
            except ModelProviderError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_exc = e
            except (httpx.HTTPError, ValueError, AttributeError) as e:
                raise ModelProviderError(f"chat thất bại: {e}") from e
            await asyncio.sleep(min(2**attempt * 0.5, 5.0) + random.uniform(0, 0.3))
        raise ModelProviderError(f"chat thất bại sau khi thử lại: {last_exc}", transient=True) from last_exc

    async def check(self) -> bool:
        """True nếu model trả lời được một ping; lỗi mạng thì log và trả False."""
        try:
            r = await self._client.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.chat_model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "stream": False,
                    "options": {"num_predict": 1},
                },
                timeout=self._check_timeout,
            )
        except httpx.HTTPError as e:
            log.warning("ollama_check_failed", error=str(e)[:160])
            return False
        return r.status_code == 200
