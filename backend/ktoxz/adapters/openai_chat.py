"""Adapter OpenAI-compatible (vLLM, v.v.) cho port `ChatModel`."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx
from pydantic import SecretStr

from ktoxz.adapters.thought_filter import strip_gemma_thought
from ktoxz.errors import ModelProviderError
from ktoxz.logging_setup import get_logger
from ktoxz.ports import JsonDict

log = get_logger(__name__)

AsyncSleep = Callable[[float], Awaitable[None]]


class OpenAIChatProvider:
    """Cài port `ChatModel` qua API OpenAI-compatible (`/chat/completions`, `/models`).

    Args:
        base_url: Gốc API OpenAI-compatible (ví dụ `http://host:8001/v1`).
        model: Tên model chính xác; không có thì báo lỗi, không fallback model khác (E3).
        api_key: Khóa Bearer tùy chọn (`SecretStr` để không lộ qua repr/log, E5).
        timeout_seconds: Timeout đọc cho `/chat/completions`.
        connect_timeout_seconds: Timeout kết nối TCP.
        check_timeout_seconds: Timeout cho `check()` gọi `/models`.
        max_attempts: Số lần thử tối đa khi gặp lỗi tạm thời (5xx, timeout, lỗi mạng, E4).
        client: httpx client dùng chung (test truyền client giả, T3).
        sleep: Hàm ngủ bất đồng bộ tiêm vào để test không ngủ thật (T3).
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: SecretStr | str = "",
        timeout_seconds: float = 120.0,
        connect_timeout_seconds: float = 10.0,
        check_timeout_seconds: float = 10.0,
        max_attempts: int = 2,
        client: httpx.AsyncClient | None = None,
        sleep: AsyncSleep = asyncio.sleep,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts phải >= 1")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        self.max_attempts = max_attempts
        self._check_timeout = check_timeout_seconds
        self._sleep = sleep
        self.last_response_model: str | None = None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=connect_timeout_seconds)
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        raw_key = self._api_key.get_secret_value().strip()
        if raw_key:
            headers["Authorization"] = f"Bearer {raw_key}"
        return headers

    @staticmethod
    def _extract_content(data: object) -> str:
        if not isinstance(data, dict):
            raise ModelProviderError("LLM trả cấu trúc JSON không hợp lệ")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelProviderError("LLM trả danh sách choices rỗng")
        first = choices[0]
        message = first.get("message") if isinstance(first, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise ModelProviderError("LLM trả nội dung rỗng")
        cleaned = strip_gemma_thought(content)
        if not cleaned.strip():
            raise ModelProviderError("LLM chỉ trả kênh suy nghĩ, không có nội dung trả lời")
        return cleaned

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str:
        """Gửi một lượt chat tới `/chat/completions`, trả nội dung text.

        Raises:
            ModelProviderError: 4xx/model không tồn tại/phản hồi rỗng (`transient=False`),
                hoặc hết lượt thử sau 5xx/timeout/connection error (`transient=True`).
        """
        payload: JsonDict = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        url = f"{self.base_url}/chat/completions"
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = await self._client.post(url, headers=self._headers(), json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < self.max_attempts:
                    await self._sleep(min(0.5 * (2 ** (attempt - 1)), 5.0))
                    continue
                raise ModelProviderError(
                    f"Model chưa sẵn sàng hoặc không kết nối được LLM: {exc}", transient=True
                ) from exc
            except httpx.HTTPError as exc:
                raise ModelProviderError(f"Gọi LLM thất bại: {exc}") from exc

            status = response.status_code
            if status >= 500:
                if attempt < self.max_attempts:
                    await self._sleep(min(0.5 * (2 ** (attempt - 1)), 5.0))
                    continue
                raise ModelProviderError(
                    f"Model chưa sẵn sàng — dịch vụ LLM trả HTTP {status}", transient=True
                )
            if status == 404:
                raise ModelProviderError(f"Không tìm thấy model: {self.model}")
            if status >= 400:
                raise ModelProviderError(
                    f"Yêu cầu tới LLM không hợp lệ (HTTP {status}): {response.text[:256]}"
                )
            try:
                data: object = response.json()
            except ValueError as exc:
                raise ModelProviderError("LLM trả JSON không hợp lệ") from exc
            content = self._extract_content(data)
            if isinstance(data, dict) and isinstance(data.get("model"), str):
                self.last_response_model = data["model"]
            return content

        raise AssertionError("unreachable: max_attempts >= 1")

    async def check(self) -> bool:
        """True nếu `GET /models` thành công và chứa đúng `self.model` (không fallback, E3)."""
        try:
            response = await self._client.get(
                f"{self.base_url}/models",
                headers=self._headers(),
                timeout=self._check_timeout,
            )
        except httpx.HTTPError as exc:
            log.warning("openai_check_failed", model=self.model, error=str(exc)[:160])
            return False
        if response.status_code != 200:
            log.warning("openai_check_status", model=self.model, status=response.status_code)
            return False
        try:
            data: object = response.json()
        except ValueError:
            log.warning("openai_check_invalid_json", model=self.model)
            return False
        models = data.get("data") if isinstance(data, dict) else None
        if not isinstance(models, list):
            return False
        return any(isinstance(row, dict) and row.get("id") == self.model for row in models)
